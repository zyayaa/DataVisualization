# Design: PDF embeddings in pgvector, served over MCP

## Components touched or added

| Component | Path | Change |
|---|---|---|
| Knowledge service | `knowledge/` (new) | A Compose service `knowledge`: one Python process that polls `knowledge/pdfs/`, embeds PDFs and serves the MCP server (ADR 0009) |
| Knowledge project | `knowledge/pyproject.toml`, `knowledge/uv.lock`, `knowledge/Dockerfile` (new) | Its own `uv` project and image; nothing added to the root `pyproject.toml` (ADR 0014) |
| Watched folder | `knowledge/pdfs/` (new) | Bind-mounted read-only at `/pdfs`. Only `.gitkeep` is committed; PDFs are git-ignored (A8) |
| Vector database | `compose.yaml`, service `vectordb` (new) | `pgvector/pgvector:0.8.7-pg16`, named volume `knowledge_pgdata`, no published port (ADR 0008) |
| LiteLLM proxy config | `litellm/config.yaml` | Gains one embedding alias routed to the user's Ollama (ADR 0011). The image tag does not change, so ADR 0007's probe is not re-run |
| Compose stack | `compose.yaml` | Two services and one volume added; `litellm`, `db`, `sandbox` and `litellm_pgdata` unchanged |
| Example env | `env.example` | Gains `KNOWLEDGE_DB_PASSWORD` |
| Ignore rules | `.gitignore` | Gains `knowledge/pdfs/*` and `!knowledge/pdfs/.gitkeep` |
| README | `README.md` | A section on running it: the model must be pulled, where to drop PDFs, the MCP URL, `docker compose logs knowledge`, the `knowledge_pgdata` volume |
| Tests | `tests/`, `tests/stack/` | New static and stack tests. Epic 001's `test_ac7_only_published_port_is_loopback_4000_on_litellm` must be amended: it asserts that `127.0.0.1:4000:4000` is the only published port, and this epic adds `127.0.0.1:8765:8765` on `knowledge` (ADR 0015). A stack test sends a request to `http://127.0.0.1:8765/mcp` with a foreign `Host` header and expects 421; another sends `Host: 127.0.0.1:8765` with a foreign `Origin` (e.g. `http://evil.example`) and expects 403; a third sends `Origin: http://localhost:3000` and expects it not refused by the check (ADR 0015) |

Files inside `knowledge/`:

- `core.py`: chunking and the reconcile step as pure functions. It imports only the standard library, so the root test run (`uv run --with pytest pytest`) can import it without the service's dependencies (ADR 0014).
- `ingest.py`: the polling loop, text extraction (pypdf, ADR 0016), the embedding call, the database writes.
- `server.py`: the entry point. It creates the schema, starts the polling loop in a daemon thread, and runs the MCP server.

## Interfaces

### MCP server (host)

- URL: `http://127.0.0.1:8765/mcp`, Streamable HTTP, no authentication, through the official `mcp` SDK (External fact "Does the official MCP Python SDK support Streamable HTTP"). Inside the container the server listens on `0.0.0.0:8765`; Compose publishes it as `127.0.0.1:8765:8765` only (ADR 0015).
- Host and Origin check (ADR 0015): `server.py` passes `transport_security` explicitly, the same settings the SDK applies by itself on a loopback bind (External facts "Does the `mcp` 2.3.0 Streamable HTTP server bound to `0.0.0.0` accept `Host: 127.0.0.1:8765`?" and "With DNS-rebinding protection on, how does `mcp` 2.3.0 treat the `Origin` header?"): a `TransportSecuritySettings` with DNS-rebinding protection on, allowed hosts `127.0.0.1:*`, `localhost:*`, `[::1]:*`, and `allowed_origins` `http://127.0.0.1:*`, `http://localhost:*`, `http://[::1]:*`. Before a tool runs, the SDK rejects a request whose `Host` is not one of these hosts with 421, including `Host: knowledge:8765` from other containers, and then a request whose `Origin` is present and not one of these origins with 403. A request with no `Origin` (a non-browser client) passes on the Host check alone.
- Tool `search`:
  - input: `query: str` (non-empty), `limit: int = 5` (1 to 20, otherwise a tool error)
  - output: a list, closest first, of `{"file_name": str, "page": int, "text": str, "distance": float}`. `page` is 1-based. `distance` is pgvector's cosine distance.
  - The query is embedded as `search_query: <query>` (ADR 0011). While Ollama or the proxy is unreachable, the tool returns a tool error naming the embedding service; the server keeps running.
- Tool `list`:
  - input: none
  - output: a list, ordered by `file_name`, of `{"file_name": str, "pages": int, "chunks": int, "embedded_at": str}` (ISO 8601). Only PDFs whose embedding finished are listed. Skipped PDFs (no text layer, unreadable) are not listed.

### Embeddings (knowledge -> litellm)

- `POST http://litellm:4000/v1/embeddings` over the Compose network, `Authorization: Bearer $LITELLM_MASTER_KEY`, body `{"model": "nomic-embed-text", "input": "<one prefixed chunk>"}`. One chunk per request. Standard-library HTTP, no client library.
- `litellm/config.yaml` gains:

```yaml
  - model_name: nomic-embed-text
    litellm_params:
      model: ollama/nomic-embed-text
      api_base: http://host.docker.internal:11435
```

- Every response vector must have exactly 768 values; any other length fails the document and is logged (ADR 0013).

### Folder contract

- Only regular files at the top level of `knowledge/pdfs/` whose name ends in `.pdf` (any case) are considered. Subfolders and other files are ignored.
- The `file_name` is the name in that folder. A rename is a delete of the old name and a new PDF under the new name.
- A file is picked up once its size and modification time are the same on two consecutive scans, five seconds apart (ADR 0010).

### Compose

```yaml
  knowledge:
    build: ./knowledge
    ports:
      - "127.0.0.1:8765:8765"
    environment:
      LITELLM_MASTER_KEY: ${LITELLM_MASTER_KEY:?set LITELLM_MASTER_KEY in .env}
      KNOWLEDGE_DB_PASSWORD: ${KNOWLEDGE_DB_PASSWORD:?set KNOWLEDGE_DB_PASSWORD in .env}
    volumes:
      - ./knowledge/pdfs:/pdfs:ro
    depends_on:
      vectordb:
        condition: service_healthy
      litellm:
        condition: service_started

  vectordb:
    image: pgvector/pgvector:0.8.7-pg16
    environment:
      POSTGRES_USER: knowledge
      POSTGRES_DB: knowledge
      POSTGRES_PASSWORD: ${KNOWLEDGE_DB_PASSWORD:?set KNOWLEDGE_DB_PASSWORD in .env}
    volumes:
      - knowledge_pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U knowledge -d knowledge"]
      interval: 5s
      timeout: 5s
      retries: 10

volumes:
  litellm_pgdata:
  knowledge_pgdata:
```

`sandbox` stays on `network_mode: none`, so it cannot reach `vectordb`, `knowledge` or `litellm`.

### Ingestion behaviour (ADR 0010)

Every five seconds the loop lists the folder and compares it with the `documents` table:

- new or changed content (SHA-256 differs from the stored one) and stable: extract, chunk, embed every chunk, then in one transaction delete the old row (its chunks cascade) and insert the document and all its chunks (A4);
- name stored but no longer on disk: delete the row; its chunks cascade (A5);
- unchanged hash: nothing, so a restart does not add chunks (Done-when 3);
- no extractable text, or pypdf cannot read it: skip, log once per name and hash, do not retry until the content changes (A3);
- the embedding call or the database fails: roll back, log, retry at the next scan. Nothing half-written is visible, and the loop never stops on an error (Done-when 5).

Size and modification time per name are cached in memory, so an unchanged file is hashed once per process start.

## Data model changes

A new database `knowledge` in `vectordb`, owned by the knowledge service. `server.py` runs this at every start; every statement is idempotent (ADR 0013):

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id          bigserial   PRIMARY KEY,
    file_name   text        NOT NULL UNIQUE,
    sha256      text        NOT NULL,
    pages       integer     NOT NULL,
    embedded_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
    id          bigserial   PRIMARY KEY,
    document_id bigint      NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page        integer     NOT NULL,   -- 1-based
    ordinal     integer     NOT NULL,   -- position within the document
    text        text        NOT NULL,   -- without the task prefix
    embedding   vector(768) NOT NULL
);

CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw
    ON chunks USING hnsw (embedding vector_cosine_ops);
```

Chunks (ADR 0012): split per page, never across pages, at most 1,500 characters each, 150 characters of overlap, cut at whitespace where there is any. Empty pages give no chunks. A document with no chunks at all counts as having no text layer.

LiteLLM's database in `db` and the volume `litellm_pgdata` are not touched.

## New dependencies

In `knowledge/pyproject.toml` only (ADR 0014), locked in `knowledge/uv.lock`:

- `mcp` (official MCP Python SDK, 2.x): the Streamable HTTP server.
- `pypdf`: text extraction per page (ADR 0016).
- `psycopg` (3, without the `binary` extra): Postgres access. The image installs `libpq5` from the distribution. Vectors are sent as pgvector's text form (`'[0.1,...]'::vector`), so no `pgvector` adapter package.

Images: `pgvector/pgvector:0.8.7-pg16` (ADR 0008) and `python:3.15-slim` as the base of `knowledge/Dockerfile`, the same base as `sandbox`. `uv` is installed in the image with `pip` and runs `uv sync --frozen`.

On the host: the user's Ollama at port 11435 with `nomic-embed-text` pulled (A2). The stack never pulls it.

## Decisions

- PDF vectors live in a separate `vectordb` service with its own volume, not in LiteLLM's `db` (ADR 0008)
- One `knowledge` service runs ingestion and the MCP server in one process (ADR 0009)
- The folder is polled every five seconds and reconciled with the database; no file-event library (ADR 0010)
- Embeddings go through a LiteLLM alias `nomic-embed-text`, called with the master key, with `search_document:` / `search_query:` prefixes (ADR 0011)
- Chunks are page-bound and at most 1,500 characters, with no tokenizer (ADR 0012)
- Vectors are stored as `vector(768)` under an HNSW cosine index, with the schema created by the service at start (ADR 0013)
- `knowledge/` is its own `uv` project and image, with a standard-library-only core for the root tests (ADR 0014)
- The MCP port is published on `127.0.0.1:8765` only; the server listens on all interfaces inside the container and keeps the SDK's DNS-rebinding protection on with the loopback allowed hosts and origins (ADR 0015)
- PDF text is extracted with pypdf (ADR 0016)

## Change to the architecture document

Apply once the epic is built.

In **Components**, add these rows to the table:

```
| Knowledge service | `knowledge/` | Compose service `knowledge`: polls `knowledge/pdfs/`, embeds PDFs into `vectordb`, serves MCP on `127.0.0.1:8765` |
| Watched PDF folder | `knowledge/pdfs/` | Bind-mounted read-only; PDFs are git-ignored |
```

and change the Compose stack row to "Implemented: services `sandbox`, `litellm`, `db`, `vectordb`, `knowledge`".

Under **Compose stack**, replace "starts three containers" with "starts five containers" and add:

```
- `vectordb`: Postgres with pgvector (`pgvector/pgvector:0.8.7-pg16`) for the PDF chunks, with no published port. Its data is in the named volume `knowledge_pgdata`, separate from `litellm_pgdata` (ADR 0008).
- `knowledge`: built from `knowledge/Dockerfile` (Python 3.15-slim, its own `uv` project in `knowledge/`, ADR 0014). One process (ADR 0009). A thread polls `/pdfs` (the bind mount of `knowledge/pdfs/`, read-only) every five seconds and reconciles it with the database: new or changed PDFs are extracted with pypdf, cut into page-bound chunks of at most 1,500 characters, embedded through the proxy and written in one transaction; deleted PDFs lose their chunks; PDFs with no text are skipped; failures are retried at the next scan (ADR 0010, 0012, 0016). The main thread serves an MCP server over Streamable HTTP at `http://127.0.0.1:8765/mcp`, with no authentication and two tools, `search` and `list`; it refuses requests whose `Host` header is not `127.0.0.1`, `localhost` or `[::1]`, and requests carrying an `Origin` that is not `http://` on one of those hosts (ADR 0015). It starts once `vectordb` is healthy and creates its schema itself (ADR 0013).
- The proxy serves the embedding alias `nomic-embed-text`, routed to the user's Ollama at `http://host.docker.internal:11435` (ADR 0011). Ollama runs on the host, outside the stack; the stack never pulls the model.
```

In **Boundaries**, replace "Only `litellm` talks to Anthropic and to `db`." with:

```
- Only `litellm` talks to Anthropic, to `db` and to the user's Ollama on the host (`host.docker.internal:11435`).
- `knowledge` calls `litellm` at `http://litellm:4000` with the master key, for embeddings only, and is the only client of `vectordb`.
- The host may call the MCP server at `http://127.0.0.1:8765/mcp`. It is not reachable from the LAN and has no authentication. It accepts only a loopback `Host` header and, when an `Origin` is sent, only a loopback `Origin`, so DNS-rebinding pages, pages from other sites and other containers on the Compose network (which reach it as `knowledge:8765`) are refused; `sandbox`, which has no network, cannot connect at all.
- `sandbox` cannot reach `vectordb` or `knowledge`.
```

In **Data model**, add:

```
`vectordb` holds the database `knowledge`, owned by the knowledge service: `documents` (one row per embedded PDF: `file_name` unique, `sha256`, `pages`, `embedded_at`) and `chunks` (`document_id` with cascade delete, 1-based `page`, `ordinal`, `text` without prefix, `embedding vector(768)` under an HNSW cosine index). The service creates it with idempotent statements at every start. The vector size is fixed by `nomic-embed-text` (768); changing the model means a new decision and re-embedding.
```

In **Dependencies**, add:

```
The stack also needs the pgvector image (`pgvector/pgvector:0.8.7-pg16`), the user's Ollama on port 11435 with `nomic-embed-text` pulled, and Docker Desktop on macOS for `host.docker.internal` (on Linux it needs a `host-gateway` mapping, not set up). The knowledge service's Python dependencies (`mcp`, `pypdf`, `psycopg`) are declared in `knowledge/pyproject.toml` and locked in `knowledge/uv.lock`, not in the root project.
```

In **Configuration and secrets**, add `KNOWLEDGE_DB_PASSWORD` to the list of names in `env.example`, and add: "`knowledge` receives `LITELLM_MASTER_KEY` and `KNOWLEDGE_DB_PASSWORD`; `vectordb` receives `KNOWLEDGE_DB_PASSWORD`."

In **Decision records**, add:

```
- 0008: PDF vectors in a separate pgvector service
- 0009: One knowledge service runs ingestion and MCP
- 0010: Poll the folder and reconcile with the database
- 0011: Embed via a LiteLLM alias with the master key
- 0012: Page-bound chunks of at most 1,500 characters
- 0013: Store 768-dimension vectors under an HNSW index
- 0014: knowledge is its own uv project and image
- 0015: Serve MCP on host loopback with a Host check
- 0016: Extract PDF text with pypdf
```

<!-- sdlc:built-from {"brief":"25865045791a"} -->
