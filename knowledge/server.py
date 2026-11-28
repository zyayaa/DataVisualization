"""Knowledge service entry point: creates the schema, then serves MCP on 0.0.0.0:8765/mcp."""

import asyncio
import os
import time

import psycopg
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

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
    server = MCPServer("knowledge")
    asyncio.run(server.run_streamable_http_async(host="0.0.0.0", port=8765, streamable_http_path="/mcp", transport_security=security))


if __name__ == "__main__":
    main()
