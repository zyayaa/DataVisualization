---
id: 002
title: "PDF embeddings in pgvector, served over MCP"
ui: none              # none | web | cli
architecture: change    # none | change
source_issue:         # optional inbox issue number
---
**Goal:** PDFs dropped into a folder are embedded automatically and stored in pgvector, and a program on the host can search them through an MCP server, all running in the Compose stack.

**Why now / problem:** The agent can only work with the parquet dataset. Nothing in the repository can read PDFs or search them by meaning. Anthropic has no embedding model, so the embeddings have to come from somewhere else.

**In scope:**
- A new Compose service whose code lives in a new top-level `knowledge/` folder. It watches `knowledge/pdfs/` for PDFs, extracts their text, splits it into chunks, embeds each chunk and stores it in pgvector
- Embeddings requested from the existing LiteLLM proxy, which forwards them to the user's Ollama server at `host.docker.internal:11435`
- A pgvector database in the stack
- An MCP server (Streamable HTTP, host only) with two tools: `search` (the closest chunks, with file name and page) and `list` (the embedded PDFs)
- README steps to run it

**Out of scope:**
- Connecting the LangGraph agent (`src/main.py`) to the MCP server (a later epic)
- Running Ollama inside Compose, or pulling or managing models
- OCR for scanned or image-only PDFs
- Other file types (Word, HTML, images)
- Uploading PDFs or triggering ingestion through MCP
- Authentication on the MCP server, and any access from the LAN
- Reranking, hybrid or keyword search
- Any UI

**Done when:** <!-- 3-6 checks, each observable -->
1. With the stack up and the user's Ollama running with the model, a PDF copied into `knowledge/pdfs/` appears in the MCP `list` tool without a restart of the stack.
2. An MCP client on the host that calls `search` with a phrase from an ingested PDF gets a chunk of that PDF among the results, showing the file name and page number.
3. After `docker compose restart`, the number of stored chunks for an already-ingested, unchanged PDF is the same as before.
4. A connection to the MCP port from an address other than `127.0.0.1` is refused.
5. While the user's Ollama is stopped, the service keeps running. A PDF added during that time shows up in `list` once Ollama is back, without a restart.

**Constraints:**
- Python, managed with `uv`, like the rest of the repository
- All of the service's code, configuration and its watched folder live under `knowledge/`. Nothing of it goes in `src/` or `workspace/`
- Embeddings go through the LiteLLM proxy, never straight to Ollama. The proxy reaches the user's Ollama at `host.docker.internal:11435`
- The embedding model is already pulled on the user's Ollama server. The stack never downloads it
- The vector size is whatever the model returns, and it must be 2,000 or less to be indexed with HNSW
- The MCP server listens on `127.0.0.1` only, over Streamable HTTP, with no authentication
- The existing services keep working, and LiteLLM's data in `litellm_pgdata` survives the change
- The sandbox stays without a network and cannot reach the new database
- Secrets live only in `.env`, and `env.example` lists any new names

**External facts:**
- Does Anthropic offer its own embedding model?
  - Answer: No. "Anthropic does not offer its own embedding model."
  - Source: https://platform.claude.com/docs/en/build-with-claude/embeddings, read 2026-11-28
- Can the LiteLLM proxy at v1.108.18 route `/v1/embeddings` to an Ollama server?
  - Answer: Yes. The `embedding()` function in the 1.108.18 release has an `elif custom_llm_provider == "ollama":` branch that uses `api_base`, and the proxy serves `/v1/embeddings`. The docs only say "Chat and embeddings" for Ollama.
  - Source: the litellm 1.108.18 wheel on PyPI (`litellm/main.py`, `litellm/proxy/proxy_server.py`) and https://docs.litellm.ai/docs/providers, read 2026-11-28
- Is there an official pgvector image, and what is the HNSW dimension limit?
  - Answer: Yes, `pgvector/pgvector` (tags such as `pg16`, `0.8.7-pg16`), at release v0.8.7. "`vector` - up to 2,000 dimensions", "`halfvec` - up to 4,000 dimensions".
  - Source: https://github.com/pgvector/pgvector and https://hub.docker.com/r/pgvector/pgvector/tags, read 2026-11-28
- Does the official MCP Python SDK support Streamable HTTP for servers?
  - Answer: Yes. "Speak every standard transport: stdio, Streamable HTTP, and SSE." The current release is `mcp` 2.3.0 (Python >=3.10 on PyPI), and the spec version is 2026-07-28.
  - Source: https://pypi.org/project/mcp/, https://github.com/modelcontextprotocol/python-sdk and https://modelcontextprotocol.io/specification/versioning, read 2026-11-28
- What does Ollama do with embedding input longer than the model's context window?
  - Answer: "If true, truncate inputs that exceed the context window. If false, returns an error." (the `truncate` parameter of `/api/embed`)
  - Source: https://docs.ollama.com/api/embed, read 2026-11-28
- Does `host.docker.internal` resolve inside a container on Docker Desktop for Mac?
  - Answer: Yes. "To connect to services running on your host, use the special DNS name" `host.docker.internal`.
  - Source: https://docs.docker.com/desktop/features/networking/networking-how-tos/, read 2026-11-28
- Can LiteLLM's container reach the user's Ollama at `host.docker.internal:11435`?
  - Answer: Yes. The user's Ollama listens on `0.0.0.0` on port 11435, not only on loopback.
  - Source: the user, 2026-11-28
- What vector size does `nomic-embed-text` return on the user's Ollama?
  - Answer: 768 (`nomic-bert.embedding_length: 768`; a `/api/embed` call returned 768 values). Ollama 0.40.13, F16, 137M. The upstream model card also describes Matryoshka sizes 512 to 64, but Ollama's API exposes no dimension option that was found.
  - Source: measured on the user's Ollama at `localhost:11435` (`/api/show`, `/api/embed`), 2026-11-28; https://huggingface.co/nomic-ai/nomic-embed-text-v1.5, read 2026-11-28
- What is the longest input `nomic-embed-text` embeds on the user's Ollama?
  - Answer: 2,048 tokens, although the model's `num_ctx` parameter is 8192. With `truncate: false`, an input of 2,032 tokens was embedded and one of about 2,060 tokens failed with "the input length exceeds the context length". `/api/show` reports `nomic-bert.context_length: 2048`.
  - Source: measured on the user's Ollama at `localhost:11435`, 2026-11-28; https://ollama.com/library/nomic-embed-text ("2K context window"), read 2026-11-28
- Does `nomic-embed-text` expect task prefixes on its inputs?
  - Answer: Yes. "the text prompt must include a task instruction prefix", with `search_document:` for documents and `search_query:` for queries. The Ollama pages do not mention it.
  - Source: https://huggingface.co/nomic-ai/nomic-embed-text-v1.5, read 2026-11-28
- Do changes on the macOS host reach a container's inotify watch through a bind mount on Docker Desktop?
  - Answer: Yes, but not as on native Linux. A test on Docker Desktop with engine 29.9.3 saw `CREATE`, `MODIFY` and `DELETE` for creating, appending to and deleting a file, with `CREATE` repeated. There was no `CLOSE_WRITE`, and a rename showed up as `DELETE` and `CREATE`, not `MOVED_TO`. So an event does not say when a file has been fully written. Docker's own docs do not describe this, and docker/for-mac issue #7246 (2024) reported `DELETE` missing.
  - Source: measured on the user's machine with `inotifywait` in an `alpine` container on a bind mount, 2026-11-28; https://github.com/docker/for-mac/issues/7246, read 2026-11-28
- Do the Python file-watching libraries offer polling?
  - Answer: Yes. `watchfiles` has `force_polling` ("always use polling instead of file system notifications") and reads `WATCHFILES_FORCE_POLLING`. `watchdog` has `PollingObserver`.
  - Source: https://watchfiles.helpmanual.io/api/watch/ and https://github.com/gorakhargosh/watchdog/blob/master/README.rst, read 2026-11-28
- Is `pgvector/pgvector:0.8.7-pg16` built like the official `postgres:16` image?
  - Answer: Yes. It runs PostgreSQL 16.16 on Debian 12 with the official `docker-entrypoint.sh` (which reads `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_INITDB_ARGS`, `POSTGRES_HOST_AUTH_METHOD`), `PGDATA=/var/lib/postgresql/data` declared as a volume, `/usr/bin/pg_isready`, and the `vector` extension files.
  - Source: `docker image inspect` of `pgvector/pgvector:0.8.7-pg16` and commands run in it on the user's machine, 2026-11-28
- Does the `mcp` 2.3.0 Streamable HTTP server bound to `0.0.0.0` accept `Host: 127.0.0.1:8765`?
  - Answer: Yes, because it then checks no Host header at all. `streamable_http_app` turns on DNS-rebinding protection (allowed hosts `127.0.0.1:*`, `localhost:*`, `[::1]:*`) only when `transport_security` is `None` and `host` is `127.0.0.1`, `localhost` or `::1`. For any other host, the default `TransportSecuritySettings` has the protection off. Passing `transport_security` explicitly turns it on whatever the bind address.
  - Source: `mcp/server/lowlevel/server.py` (`streamable_http_app`) and `mcp/server/transport_security.py` in the `mcp` 2.3.0 package installed from PyPI, read 2026-11-28
- Does the `nomic-embed-text` tokenizer produce more than one token per character?
  - Answer: No, not in the texts measured. For 1,517 characters (the `search_document: ` prefix plus 1,500 random characters), the count was 1,506 tokens for punctuation and for CJK, 939 for digits, about 700 to 820 for accented letters, mixed symbols and maths, and 7 for emoji.
  - Source: measured with `/api/embed` (`prompt_eval_count`, `truncate: false`) on the user's Ollama at `localhost:11435`, 2026-11-28
- Do the current `mcp`, `pypdf` and `psycopg` releases install on Python 3.15, and is there a `python:3.15-slim` image with `libpq5`?
  - Answer: Yes. `mcp` 2.3.0, `pypdf` 7.2.0 and `psycopg` 3.3.9 (with `psycopg[binary]`) installed and imported on CPython 3.15.2. `python:3.15-slim` exists (Python 3.15.2, Debian 13), and `libpq5` 17.12 is available from its apt sources.
  - Source: `uv pip install` on CPython 3.15.2, and `docker pull` / `apt-cache policy` in `python:3.15-slim` on the user's machine, 2026-11-28
- With DNS-rebinding protection on, how does `mcp` 2.3.0 treat the `Origin` header?
  - Answer: A request with no `Origin` passes ("Origin can be absent for same-origin requests"). A request with an `Origin` passes only if it matches `allowed_origins` (exact, or a `scheme://host:*` pattern), otherwise it gets 403 "Invalid Origin header". A wrong `Host` gets 421 "Invalid Host header", checked first. With `allowed_origins` left empty, every request that carries an `Origin` is refused. The SDK's own loopback default sets `allowed_origins` to `http://127.0.0.1:*`, `http://localhost:*`, `http://[::1]:*`.
  - Source: `mcp/server/transport_security.py` (`_validate_origin`, `validate_request`) and `mcp/server/lowlevel/server.py` in the `mcp` 2.3.0 package installed from PyPI, read 2026-11-28

**Assumptions:** <!-- what Claude assumed after the interview, each with its id (A1, A2, ...), or "none". Tick one to keep it; strike it through and tick it to reject it. An id is never deleted, renumbered or used again. An unticked assumption fails sdlc-lint. -->
- [x] A1: ~~The watched folder is `workspace/pdfs/`, inside the existing data folder.~~
- [x] A2: The embedding model is `nomic-embed-text`, already pulled on the user's Ollama. Its name is set in the LiteLLM config.
- [x] A3: A PDF with no text layer is skipped and logged, not embedded.
- [x] A4: A PDF whose content changes is embedded again, replacing its old chunks.
- [x] A5: When a PDF is deleted from the folder, its chunks are removed from the database.
- [x] A6: The pgvector data lives in a named volume, so it survives `docker compose down` and is lost only with `down -v`, the same as `litellm_pgdata`.
- [x] A7: The supported platform is Docker Desktop on macOS. Plain Docker Engine on Linux is not checked: there, `host.docker.internal` needs a `host-gateway` mapping.
- [x] A8: PDFs placed in `knowledge/pdfs/` are git-ignored. No PDF gets committed, so no Git LFS rule is needed.
