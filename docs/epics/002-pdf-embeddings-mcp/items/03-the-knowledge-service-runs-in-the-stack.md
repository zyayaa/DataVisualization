---
id: 002/03
title: The knowledge service runs in the stack, creates its schema and answers MCP on host loopback only, refusing foreign Host and Origin headers
type: feature
size: M
risk: high
ui: none
hitl: true
---
## Context
Adds the `knowledge` service: its own `uv` project and image in `knowledge/`, and a Compose service that builds and starts it after `vectordb` is healthy. At every start `server.py` creates the `documents` and `chunks` tables and the HNSW index, then serves an MCP endpoint at `http://127.0.0.1:8765/mcp` (no tools yet). A host client without an `Origin` connects; a foreign `Host` gets 421, a foreign `Origin` gets 403, and the port is published on host loopback only, so it cannot be reached from the LAN (Done when 4). High risk: it opens a port and sets the security boundary (ADR 0015). It relies on item 01's `vectordb` and `KNOWLEDGE_DB_PASSWORD`.
## Acceptance criteria
- AC1: Given `knowledge/pyproject.toml` and `knowledge/uv.lock` When they are parsed Then `requires-python` is `>=3.15`, the runtime dependencies are exactly `mcp` (2.x) and `psycopg` without the `binary` extra, and the lock exists and locks `mcp` and `psycopg`  — check: test
- AC2: Given `knowledge/Dockerfile` and `knowledge/.dockerignore` When they are read Then the Dockerfile starts `FROM python:3.15-slim`, installs `libpq5`, installs `uv` with `pip` and runs `uv sync --frozen`, and `.dockerignore` excludes `pdfs` and `.venv`  — check: test
- AC3: Given `compose.yaml` When it is parsed Then `knowledge` has build context `./knowledge`, an environment of exactly `LITELLM_MASTER_KEY` and `KNOWLEDGE_DB_PASSWORD` each `${NAME:?…}`, exactly one volume `./knowledge/pdfs:/pdfs:ro`, `depends_on` `vectordb` with `service_healthy` and `litellm` with `service_started`, and `LITELLM_MASTER_KEY` is interpolated in no service other than `litellm` and `knowledge`  — check: test
- AC4: Given `compose.yaml` When it is parsed Then across all services the published ports are exactly `127.0.0.1:4000:4000` on `litellm` and `127.0.0.1:8765:8765` on `knowledge`  — check: test
- AC5: Given the committed `.gitignore` When `git check-ignore` is run Then it names a rule of that file for `knowledge/pdfs/report.pdf`, and `knowledge/pdfs/.gitkeep` is tracked and not ignored  — check: test
- AC6: Given `knowledge/server.py` read as text (not imported) When its transport settings are inspected Then it passes a `TransportSecuritySettings` with DNS-rebinding protection on, allowed hosts exactly `127.0.0.1:*`, `localhost:*`, `[::1]:*` and allowed origins exactly `http://127.0.0.1:*`, `http://localhost:*`, `http://[::1]:*`  — check: test
- AC7: Given `STACK_TESTS` is unset When pytest runs `tests/stack/test_knowledge_server.py` Then it exits 0, runs no test, and reports as skipped the eight tests `test_knowledge_is_running`, `test_schema_exists`, `test_mcp_initialize_succeeds_on_loopback`, `test_foreign_host_gets_421`, `test_foreign_origin_gets_403`, `test_loopback_origin_is_not_refused`, `test_mcp_port_is_loopback_only` and `test_lan_address_is_refused`  — check: test
- AC8: Given `STACK_TESTS` is unset When `uv run --with pytest pytest` runs Then it exits 0, with epic 001's tests included and only the ones declared under Technical notes amended  — check: command
## Edge cases
- Epic 001's `test_ac12` (no mount of the repository root, `.env` or the Docker socket) and `test_ac11` (no `env_file`, no bare pass-through) keep passing.
- `knowledge/uv.lock` is generated with `uv lock` in `knowledge/`, never written by hand; the root `pyproject.toml` and `uv.lock` are not touched (ADR 0014). If `uv lock` cannot reach PyPI, stop and report `BLOCKED`.
- The generated `knowledge/uv.lock` does not count against the 400-line size ceiling (user decision, `decisions.md`).
- `.gitkeep` is the only file under `knowledge/pdfs/` that is committed.
- Live (person): `vectordb` is healthy before it accepts the `knowledge` user's connection on first initialisation; the schema step retries until it connects and never exits on a refused connection.
- Live (person): a second start runs the schema again without error (every statement is `IF NOT EXISTS`).
- Live (person): `Host: knowledge:8765`, as another container sends it, is refused like any foreign host (ADR 0015).
- Live (person): port 8765 is already taken on the host; `up` fails naming the port. Report it; the port does not move.
- Live (person): the image fails to build on Python 3.15. Report it as a block.
- Live (person): the host has no non-loopback IPv4 address; `test_lan_address_is_refused` is skipped with a reason.
## Out of scope
- The polling loop, pypdf, the embedding call and any write to `documents` or `chunks` (item 04; `pypdf` is added there).
- The `search` and `list` tools (items 04 and 05); the server registers no tool here.
- README and `CLAUDE.md` (item 05).
- Any authentication on the MCP server, and any access from the LAN.
## Technical notes
Interfaces/contracts: `server.py` connects to `host=vectordb dbname=knowledge user=knowledge password=$KNOWLEDGE_DB_PASSWORD`, retrying until it accepts; runs the schema statements of `design.md`, "Data model changes", at every start (`vector(768)`, index `chunks_embedding_hnsw` using `hnsw` with `vector_cosine_ops`); serves Streamable HTTP on `0.0.0.0:8765`, path `/mcp`, with `transport_security` passed explicitly (AC6). How the 2.x server is constructed is the implementer's choice. Item 02's `core.py` is not needed yet. Compose block as in `design.md`, "Compose". Log lines never carry a key, a password or chunk text.
Stack-suite fixtures in `tests/stack/conftest.py` (added by this item): `MCP_URL = "http://127.0.0.1:8765/mcp"`; `stack_up` now runs `up -d --build`; `mcp_post(headers, body) -> int` (HTTP status, no session, standard library only); `mcp(stack_up) -> McpSession` (waits up to 180 s for `initialize`, handles JSON and `text/event-stream` replies, `tools() -> set[str]`, `call(name, arguments) -> tuple[bool, Any]`). Stack tests in `tests/stack/test_knowledge_server.py` use the names and assertions of the plan's slice 03 rows (421 for `Host: evil.example:8765` and `Host: knowledge:8765`; 403 for `Origin: http://evil.example` with `Host: 127.0.0.1:8765`; `Origin: http://localhost:3000` gets neither; Docker reports 8765/tcp bound to `127.0.0.1` only; a TCP connection to the host's first non-loopback IPv4 address on 8765 fails). They are not locked.
Files expected to change: `knowledge/pyproject.toml`, `knowledge/uv.lock`, `knowledge/Dockerfile`, `knowledge/.dockerignore`, `knowledge/server.py`, `knowledge/pdfs/.gitkeep` (all new), `compose.yaml`, `.gitignore` (adds `knowledge/pdfs/*` and `!knowledge/pdfs/.gitkeep`), `tests/test_proxy_files.py`, `tests/test_knowledge_service_files.py` (new), `tests/stack/conftest.py`, `tests/stack/test_knowledge_server.py` (new)
Existing tests expected to change:
- `tests/test_proxy_files.py`: `test_ac7_only_published_port_is_loopback_4000_on_litellm` asserts `127.0.0.1:4000:4000` is the only published port. It is amended to expect exactly that port on `litellm` and `127.0.0.1:8765:8765` on `knowledge` (ADR 0015). The session records this `test-amendment` in `decisions.md`.
- `tests/stack/conftest.py`: `stack_up` runs `up -d --build` so a changed image is rebuilt; `mcp_post`, `mcp` and `MCP_URL` are added.
Dependencies to add: `mcp` (2.x; the Streamable HTTP server) and `psycopg` (3, no `binary` extra; the schema and later the tools' queries), both in `knowledge/pyproject.toml` and `knowledge/uv.lock` only (ADR 0014).
Docs to update: none (item 05)
## Manual checks
none (what needs the running stack is the human step)
## Human step
When the item pauses for you, on the item's branch: (1) run `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v` (it now builds the `knowledge` image; the first build takes minutes); (2) from another device on your LAN, or with `curl` to your Mac's LAN address, try `http://<lan-ip>:8765/mcp` and see the connection refused; (3) run `docker compose restart knowledge` and see in `docker compose logs knowledge` that it starts again with no schema error; (4) merge only if all of that holds, otherwise tell the session what failed, pasting only the pytest summary.

<!-- sdlc:built-from {"slice":"08bf13325bd9"} -->
