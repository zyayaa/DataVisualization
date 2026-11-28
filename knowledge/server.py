"""Knowledge service entry point: creates the schema, then serves MCP on 0.0.0.0:8765/mcp."""

import asyncio
import json
import os
import threading
import time
import urllib.request

import psycopg
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

import ingest
from core import EMBEDDING_DIM, QUERY_PREFIX

SCHEMA = [
    "CREATE EXTENSION IF NOT EXISTS vector",
    """CREATE TABLE IF NOT EXISTS documents (
        id          bigserial   PRIMARY KEY,
        file_name   text        NOT NULL UNIQUE,
        sha256      text        NOT NULL,
        pages       integer     NOT NULL,
        embedded_at timestamptz NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS chunks (
        id          bigserial   PRIMARY KEY,
        document_id bigint      NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
        page        integer     NOT NULL,
        ordinal     integer     NOT NULL,
        text        text        NOT NULL,
        embedding   vector(768) NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
        ON chunks USING hnsw (embedding vector_cosine_ops)""",
]


def connect() -> psycopg.Connection:
    """Retry until vectordb accepts the connection; never log the password."""
    conninfo = f"host=vectordb dbname=knowledge user=knowledge password={os.environ['KNOWLEDGE_DB_PASSWORD']}"
    while True:
        try:
            return psycopg.connect(conninfo, autocommit=True)
        except psycopg.OperationalError as e:
            print(f"vectordb not ready: {type(e).__name__}", flush=True)
            time.sleep(2)


def embed_query(query: str) -> str:
    """The query as a pgvector literal; any failure is reported as an embedding-service error."""
    request = urllib.request.Request(
        ingest.EMBEDDINGS_URL,
        data=json.dumps({"model": "nomic-embed-text", "input": QUERY_PREFIX + query}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {os.environ['LITELLM_MASTER_KEY']}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            vector = json.load(response)["data"][0]["embedding"]
        if len(vector) != EMBEDDING_DIM:
            raise ValueError("wrong vector length")
    except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
        raise ToolError(f"The embedding service is unavailable ({type(e).__name__}); try again later") from None
    return "[" + ",".join(repr(float(v)) for v in vector) + "]"


def create_schema() -> None:
    with connect() as conn:
        for statement in SCHEMA:
            conn.execute(statement)
    print("schema ready", flush=True)


def main() -> None:
    create_schema()
    security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"],
        allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"],
    )
    threading.Thread(target=ingest.run, args=(connect,), daemon=True).start()
    server = MCPServer("knowledge")

    @server.tool(name="list")
    def list_documents() -> list[dict]:
        """List the embedded PDFs: file name, pages, chunks and embedding time."""
        with connect() as conn:
            rows = conn.execute(
                """SELECT d.file_name, d.pages, count(c.id), d.embedded_at FROM documents d
                   LEFT JOIN chunks c ON c.document_id = d.id GROUP BY d.id ORDER BY d.file_name"""
            ).fetchall()
        return [{"file_name": n, "pages": p, "chunks": c, "embedded_at": t.isoformat()} for n, p, c, t in rows]

    @server.tool(name="search")
    def search(query: str, limit: int = 5) -> list[dict]:
        """Closest PDF chunks to a phrase, closest first: file name, 1-based page, text and cosine distance."""
        if not query.strip():
            raise ToolError("query must not be empty")
        if not 1 <= limit <= 20:
            raise ToolError("limit must be between 1 and 20")
        vector = embed_query(query)
        with connect() as conn:
            rows = conn.execute(
                """SELECT d.file_name, c.page, c.text, c.embedding <=> %s::vector AS distance
                   FROM chunks c JOIN documents d ON d.id = c.document_id ORDER BY distance LIMIT %s""",
                (vector, limit),
            ).fetchall()
        return [{"file_name": n, "page": p, "text": t, "distance": float(d)} for n, p, t, d in rows]

    asyncio.run(server.run_streamable_http_async(host="0.0.0.0", port=8765, streamable_http_path="/mcp", transport_security=security))


if __name__ == "__main__":
    main()
