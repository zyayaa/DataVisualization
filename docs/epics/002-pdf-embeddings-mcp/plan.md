# Plan: PDF embeddings in pgvector, served over MCP

## Interfaces and contracts

**Fixed by the design (not restated in full here).** The `vectordb` and `knowledge` Compose blocks, the `documents` / `chunks` schema, the embedding alias in `litellm/config.yaml`, the MCP tools `search` and `list`, the folder contract and the ingestion behaviour are exactly as in `design.md`, "Interfaces" and "Data model changes". ADR 0008 to 0016 hold the reasons. The root `pyproject.toml` and `uv.lock` never change in this epic (ADR 0014).

**Limits of the item pipeline that shape every slice.**
- The root check `uv run --with pytest pytest` runs in the root environment, which has no `mcp`, `pypdf` or `psycopg`. Only `knowledge/core.py` (standard library only) can be imported by a test. `ingest.py` and `server.py` are proven by the stack suite, which only a person runs (ADR 0014).
- `.sdlc.json` names no `services` and no `run`, and no worker can read `.env`. So no worker and no verifier can start the stack or reach the user's Ollama. Every slice says `Manual checks: none`, and what needs the running stack is the slice's human step.
- A skipped stack test exits 0 and cannot be a criterion. As in epic 001, a locked static test proves that each new stack module exists, is collected under its contract names and is skipped without `STACK_TESTS=1`. The implementer writes the stack modules to the contract below; they are not locked, so a fault found on a person's first run is fixed in a fix round.
- There is no CI workflow, and no item may add one.

**Shared constants and pure functions: `knowledge/core.py` (slice 02).** Standard library only. `knowledge/` is not a package; tests load `core.py` by its path.
```python
CHUNK_CHARS = 1500
OVERLAP_CHARS = 150
EMBEDDING_DIM = 768
DOCUMENT_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "

def chunk_pages(pages: Sequence[str]) -> list[tuple[int, str]]
    # (1-based page number, chunk text), in page order then text order
def is_pdf_name(name: str) -> bool
    # a top-level name ending in ".pdf", any letter case
def stable_names(previous: Mapping[str, tuple[int, int]],
                 current: Mapping[str, tuple[int, int]]) -> set[str]
    # (size, mtime_ns) per name, from two consecutive scans
def reconcile(on_disk: Collection[str],
              hashes: Mapping[str, str],          # SHA-256 of the stable names only
              stored: Mapping[str, str],          # file_name -> sha256 in `documents`
              skipped: Collection[tuple[str, str]]  # (file_name, sha256) already skipped
              ) -> tuple[list[str], list[str]]    # (to_embed, to_delete), each sorted by name
```

**Chunking rules (ADR 0012).** For each page on its own: drop NUL characters (Postgres `text` rejects them), collapse every whitespace run to one space and strip the ends. An empty result gives no chunk. A text of at most 1,500 characters is one chunk. Otherwise each chunk has at most 1,500 characters and, unless it is the page's last, ends at the last space inside its 1,500 characters, provided that leaves a chunk longer than 150 characters; failing that it is cut hard at 1,500. Chunk `i+1` of a page begins with the last 150 characters of chunk `i` (left-stripped). No chunk has leading or trailing whitespace, and joining a page's chunks with their overlaps removed gives back its collapsed text, up to the single spaces at cut points.

**Service modules.**
- `knowledge/server.py` (slice 03, extended in 04 and 05): the entry point. Connects to `host=vectordb dbname=knowledge user=knowledge password=$KNOWLEDGE_DB_PASSWORD`, retrying until it accepts. Runs the design's schema statements at every start. From slice 04 it starts the polling loop in a daemon thread. Serves Streamable HTTP on `0.0.0.0:8765`, path `/mcp`, with `transport_security` passed explicitly: DNS-rebinding protection on, allowed hosts `127.0.0.1:*`, `localhost:*`, `[::1]:*`, allowed origins `http://127.0.0.1:*`, `http://localhost:*`, `http://[::1]:*` (ADR 0015). Each tool opens its own short connection.
- `knowledge/ingest.py` (slice 04): the polling loop every 5 seconds over `/pdfs`, pypdf extraction, `POST http://litellm:4000/v1/embeddings` with the standard library, one prefixed chunk per request, `Authorization: Bearer $LITELLM_MASTER_KEY`, and the database writes. A vector whose length is not `EMBEDDING_DIM` fails the document.
- Log lines (stdout, one per event, read by the stack suite). Never a key, a password or a chunk's text:
  - `embedded <file_name> (<pages> pages, <chunks> chunks)`
  - `deleted <file_name>`
  - `skipped <file_name>: <reason>`, once per name and hash
  - `failed <file_name>: <reason>`, retried at the next scan

**Compose and files that every slice keeps true.**
- `KNOWLEDGE_DB_PASSWORD` is interpolated only in `vectordb` and `knowledge`. `LITELLM_MASTER_KEY` only in `litellm` and `knowledge`. `sandbox` keeps `network_mode: none` and no environment.
- The names in `env.example` equal the names interpolated in `compose.yaml` (epic 001's `test_ac17`).
- Published ports from slice 03 on: exactly `127.0.0.1:4000:4000` on `litellm` and `127.0.0.1:8765:8765` on `knowledge`.
- `litellm_pgdata` is mounted by `db` only, `knowledge_pgdata` by `vectordb` only.
- Nothing of the service goes in `src/` or `workspace/`. `knowledge/.dockerignore` keeps `pdfs/` and `.venv/` out of the image.

**Stack-suite fixtures (`tests/stack/conftest.py`).** Existing fixtures stay. Additions, written by the implementer:
```python
MCP_URL = "http://127.0.0.1:8765/mcp"
# slice 03: stack_up now runs `up -d --build`, so a changed knowledge image is rebuilt
@pytest.fixture(scope="session")
def mcp_post() -> Callable[[dict[str, str], dict], int]
    # (extra headers, JSON-RPC body) -> HTTP status; no session; standard library only
@pytest.fixture(scope="session")
def mcp(stack_up) -> McpSession
    # waits up to 180 s for `initialize`; handles JSON and text/event-stream replies
    # McpSession.tools() -> set[str]
    # McpSession.call(name: str, arguments: dict) -> tuple[bool, Any]  # (is_error, parsed result)
# slice 04
@pytest.fixture
def drop_pdf(repo_root) -> Callable[[list[str]], str]
    # writes a PDF built with the standard library (one line of text per page; "" = a page
    # with no text) as knowledge/pdfs/stack-test-<uuid>.pdf, returns its name; removes it at teardown
```
Database checks run `docker compose exec -T vectordb psql -U knowledge -d knowledge -tAc <sql>` through the existing `docker_compose` fixture. Secrecy rules of epic 001 hold: no `.env` value in an assertion, a test id or a log line.

**Stack-suite contract.** A person runs `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v`. Test names are exact; a locked static test checks them.

| Slice | File | Test | Asserts | Done when |
|---|---|---|---|---|
| 01 | `test_vectordb.py` | `test_vectordb_is_healthy` | Docker reports `vectordb` healthy | |
| 01 | | `test_vector_extension_is_available` | `pg_available_extensions` lists `vector` in database `knowledge` | |
| 01 | | `test_vectordb_publishes_no_port` | no host binding on `vectordb` | |
| 01 | | `test_databases_use_separate_volumes` | `db` mounts the project's `litellm_pgdata`, `vectordb` its `knowledge_pgdata` | |
| 01 | | `test_sandbox_cannot_reach_vectordb` | a TCP connection from Python in `sandbox` to `vectordb:5432` fails | |
| 01 | | `test_proxy_embeds_with_768_values` | `POST /v1/embeddings`, master key, model `nomic-embed-text`, input `search_document: hello` returns 200 and one vector of 768 numbers | 1, 2 |
| 03 | `test_knowledge_server.py` | `test_knowledge_is_running` | the `knowledge` container is running | |
| 03 | | `test_schema_exists` | tables `documents` and `chunks` exist, `chunks.embedding` is `vector(768)`, index `chunks_embedding_hnsw` uses `hnsw` | |
| 03 | | `test_mcp_initialize_succeeds_on_loopback` | `initialize` to `MCP_URL` with no `Origin` succeeds | |
| 03 | | `test_foreign_host_gets_421` | cases `Host: evil.example:8765` and `Host: knowledge:8765` each get 421 | 4 |
| 03 | | `test_foreign_origin_gets_403` | `Host: 127.0.0.1:8765` with `Origin: http://evil.example` gets 403 | 4 |
| 03 | | `test_loopback_origin_is_not_refused` | `Origin: http://localhost:3000` gets neither 403 nor 421 | |
| 03 | | `test_mcp_port_is_loopback_only` | Docker reports 8765/tcp bound to `127.0.0.1` only | 4 |
| 03 | | `test_lan_address_is_refused` | a TCP connection to the host's first non-loopback IPv4 address on 8765 fails; skipped with a reason when the host has none | 4 |
| 04 | `test_knowledge_ingest.py` | `test_copied_pdf_appears_in_list` | a dropped 2-page PDF appears in `list` within 120 s with `pages` 2, `chunks` ≥ 2 and an ISO 8601 `embedded_at` | 1 |
| 04 | | `test_changed_pdf_is_embedded_again` | overwriting it with 3 pages gives `pages` 3 and a later `embedded_at` in `list` | |
| 04 | | `test_deleted_pdf_leaves_list_and_database` | after deletion the name leaves `list` within 60 s and no row of it remains in `documents` or `chunks` | |
| 04 | | `test_pdf_without_text_is_skipped` | a PDF of empty pages is not listed after 30 s, `knowledge` is still running, and the log has exactly one `skipped <name>` line | |
| 04 | | `test_restart_keeps_chunk_count` | `docker compose restart`, then 30 s: the dropped PDF's `chunks` in `list` and its row count in `chunks` are unchanged | 3 |
| 04 | | `test_embedding_outage_is_retried` | with `litellm` stopped, a dropped PDF is not listed after 30 s, `knowledge` is running and a `failed <name>` line is logged; after `litellm` starts again it is listed within 120 s. `litellm` is started again even on failure | 5 |
| 05 | `test_knowledge_search.py` | `test_mcp_offers_search_and_list` | `tools()` is exactly `{"search", "list"}` | |
| 05 | | `test_search_finds_the_page_of_a_phrase` | for a dropped PDF whose page 2 holds a unique sentence, `search` with that sentence returns, among its results, an entry with that `file_name` and `page` 2; results carry the four keys and are ordered by ascending `distance` | 2 |
| 05 | | `test_search_rejects_bad_arguments` | cases: `limit` 1 gives at most one result; `limit` 0, `limit` 21 and an empty `query` each give a tool error | |
| 05 | | `test_search_during_embedding_outage_is_a_tool_error` | with `litellm` stopped, `search` gives a tool error whose text names the embedding service, and `knowledge` keeps running; `litellm` is started again even on failure | 5 |

## Slices

### 01 · The proxy embeds text with `nomic-embed-text` and the stack runs a separate pgvector database
- Capability: A caller holding the master key gets a 768-value embedding from `POST http://127.0.0.1:4000/v1/embeddings` with model `nomic-embed-text`, served by the user's Ollama through the proxy. `docker compose up -d` also starts `vectordb` (pgvector, healthy, no published port) on its own volume `knowledge_pgdata`, with its password from `.env`. LiteLLM's database and volume are untouched, and the sandbox cannot reach the new database.
- Covers: none on its own (Done when 1, 2 and 5 rest on its alias and database)
- Draft criteria:
  - `compose.yaml` defines `vectordb` with image exactly `pgvector/pgvector:0.8.7-pg16`, `POSTGRES_USER=knowledge`, `POSTGRES_DB=knowledge`, `POSTGRES_PASSWORD` as `${KNOWLEDGE_DB_PASSWORD:?…}`, and no `ports`; `KNOWLEDGE_DB_PASSWORD` is interpolated in no service other than `vectordb` and `knowledge`. (test)
  - The named volume `knowledge_pgdata` is declared and mounted by `vectordb` at `/var/lib/postgresql/data`, and by no other service; `vectordb` does not mount `litellm_pgdata`. (test)
  - `vectordb` declares a health check whose test is `pg_isready -U knowledge -d knowledge`, with interval 5s, timeout 5s and 10 retries. (test)
  - `env.example` defines `KNOWLEDGE_DB_PASSWORD` with a comment line directly above it and a placeholder of letters, digits, `-` and `_` only. (test)
  - `litellm/config.yaml` maps the alias `nomic-embed-text` to `model: ollama/nomic-embed-text` with `api_base: http://host.docker.internal:11435`, and that entry carries no `api_key`; the aliases are exactly `haiku` and `nomic-embed-text`, and `haiku` is unchanged. (test)
  - With `STACK_TESTS` unset, pytest on `tests/stack/test_vectordb.py` exits 0, runs no test, and reports as skipped the six slice-01 tests of the stack-suite contract. (test)
  - With `STACK_TESTS` unset, `uv run --with pytest pytest` exits 0, with epic 001's tests included and only the declared one amended. (command)
- Edge cases:
  - Files: epic 001's `test_ac17` (env names equal interpolations) and `test_ac10` (every interpolation is `${NAME:?message}`) must keep passing with the new name.
  - Files: `test_ac26` forbids config keys containing `forward`, `system` or `user-agent`; the alias uses none.
  - Files: the `sandbox` service is not touched; its static tests keep passing.
  - Live (person): an existing `.env` without `KNOWLEDGE_DB_PASSWORD` makes `docker compose up` refuse to start, naming the variable. That is intended.
  - Live (person): the first embedding call after Ollama loads the model can take tens of seconds; the stack test allows 120 s.
  - Live (person): Ollama is not running. `test_proxy_embeds_with_768_values` fails; the person starts Ollama and reruns, it is not a code fault.
- Files expected to change: `compose.yaml`, `env.example`, `litellm/config.yaml`, `tests/test_claude_setup.py`, `tests/test_knowledge_stack_files.py` (new), `tests/stack/test_vectordb.py` (new)
- Existing tests expected to change: `tests/test_claude_setup.py`: `test_config_maps_each_alias_to_an_anthropic_model_with_the_key` asserts the alias set is exactly `{"haiku"}` and that every alias maps to `anthropic/claude-…` with the Anthropic key; it is narrowed to the aliases other than `nomic-embed-text`, so `haiku` keeps exactly its current checks.
- Dependencies to add: none (the image `pgvector/pgvector:0.8.7-pg16` is in the design's "New dependencies")
- Docs to update: none (README and `CLAUDE.md` in slice 05)
- Manual checks: none
- Type: feature · Size: S · Risk: high · UI: none · Human step: When the item pauses for you, on the item's branch, with your Ollama listening on port 11435 and `nomic-embed-text` pulled: (1) add `KNOWLEDGE_DB_PASSWORD` to `.env` (letters, digits, `-`, `_`); (2) run `docker compose up -d`, then `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v`; (3) log in at `http://127.0.0.1:4000/ui` and see your LiteLLM settings still there, and `docker volume ls` shows both `data-visualization-agent_litellm_pgdata` and `data-visualization-agent_knowledge_pgdata`; (4) merge only if all of that holds, otherwise tell the session what failed, pasting only the pytest summary. Never paste `.env`, `docker compose config` or `docker inspect` output.

### 02 · The knowledge core chunks page text and decides what to embed, delete or leave
- Capability: A caller of `knowledge/core.py` gets page-bound chunks of at most 1,500 characters from a PDF's page texts, and, from two folder scans and the stored documents, the list of PDFs to embed and to delete. Unchanged PDFs, unstable files and already-skipped PDFs produce no work, which is what keeps a restart from adding chunks.
- Covers: Done when 3 (the decision that an unchanged PDF needs no work)
- Draft criteria:
  - `knowledge/core.py` imports only standard-library modules, and defines `CHUNK_CHARS` 1500, `OVERLAP_CHARS` 150, `EMBEDDING_DIM` 768, `DOCUMENT_PREFIX` `"search_document: "` and `QUERY_PREFIX` `"search_query: "`. (test)
  - `chunk_pages` keeps pages apart and numbers them from 1. (test)
    - case: `[]` gives `[]`
    - case: `["", "  \n\t ", "b"]` gives `[(3, "b")]`
    - case: `["one", "two"]` gives `[(1, "one"), (2, "two")]`
    - case: a page `"a  \n\n b\x00c"` gives `[(1, "a bc")]`
  - `chunk_pages` cuts a long page by the size, overlap and whitespace rules of the plan. (test)
    - case: a page of exactly 1,500 non-space characters gives one chunk
    - case: 1,501 non-space characters give two chunks; the first is 1,500 long and the second begins with its last 150 characters
    - case: 4,000 characters of words give chunks of at most 1,500 characters, each but the last ending at a word boundary, each later one beginning with the previous one's last 150 characters (left-stripped)
    - case: a single space at position 100 followed by 2,000 non-space characters gives a first chunk cut hard at 1,500, not at the space
    - case: 1,500 accented or CJK characters count as 1,500 characters
  - For any page texts, `chunk_pages` returns the same result on every call, no chunk has leading or trailing whitespace, and joining a page's chunks with their overlaps removed gives back its collapsed text up to the single spaces at cut points. (test)
  - `is_pdf_name` accepts top-level PDF names in any case. (test)
    - case: `report.pdf`, `REPORT.PDF` and `a.Pdf` give True
    - case: `report.pdf.txt`, `notes.txt`, `pdf` and `report.pdfx` give False
  - `stable_names` returns the names whose `(size, mtime_ns)` is the same in both scans. (test)
    - case: same name and pair in both gives the name
    - case: a name only in `current` (first seen, or the first scan after a start) is not stable
    - case: the size differs, or the time differs, is not stable
    - case: a name only in `previous` is not stable
  - `reconcile` returns `(to_embed, to_delete)`, each sorted. (test)
    - case: stable, no stored row gives embed
    - case: stable, stored with the same hash gives nothing
    - case: stable, stored with another hash gives embed
    - case: stored, not on disk gives delete
    - case: on disk but not stable (no hash), stored, gives neither embed nor delete
    - case: on disk but not stable, not stored, gives nothing
    - case: stable with `(name, hash)` in `skipped` gives nothing; the same name with another hash gives embed
    - case: everything empty gives `([], [])`
  - With `STACK_TESTS` unset, `uv run --with pytest pytest` exits 0. (command)
- Edge cases:
  - A chunk cut at the last space must still be longer than the overlap, or the next chunk would not move forward; the hard-cut case guards that.
  - Characters are Python string characters, not bytes and not tokens (ADR 0012).
  - `reconcile` never deletes a name that is still on disk, even if it is changing size.
  - `core.py` is loaded by path in the root environment, which may run another Python than the image; it uses nothing newer than the root environment's Python.
- Files expected to change: `knowledge/core.py` (new), `tests/test_knowledge_core.py` (new)
- Existing tests expected to change: none
- Dependencies to add: none
- Docs to update: none
- Manual checks: none
- Type: feature · Size: M · Risk: low · UI: none · Human step: none

### 03 · The knowledge service runs in the stack, creates its schema and answers MCP on host loopback only, refusing foreign Host and Origin headers
- Capability: `docker compose up -d` builds and starts `knowledge`, which creates the `documents` and `chunks` tables and the HNSW index in `vectordb` at every start and serves an MCP endpoint at `http://127.0.0.1:8765/mcp` (no tools yet). A host client without an `Origin` connects. A request with a foreign `Host` gets 421, one with a foreign `Origin` gets 403, and the port cannot be reached from the LAN.
- Covers: Done when 4
- Draft criteria:
  - `knowledge/pyproject.toml` declares `requires-python = ">=3.15"` and, as runtime dependencies, exactly `mcp` (2.x) and `psycopg` without the `binary` extra; `knowledge/uv.lock` exists and locks `mcp` and `psycopg`. (test)
  - `knowledge/Dockerfile` starts `FROM python:3.15-slim`, installs `libpq5`, installs `uv` with `pip` and runs `uv sync --frozen`; `knowledge/.dockerignore` excludes `pdfs` and `.venv`. (test)
  - `compose.yaml` defines `knowledge` with build context `./knowledge`; an environment of exactly `LITELLM_MASTER_KEY` and `KNOWLEDGE_DB_PASSWORD`, each `${NAME:?…}`; exactly one volume, `./knowledge/pdfs` at `/pdfs`, read-only; and `depends_on` `vectordb` with `service_healthy` and `litellm` with `service_started`. `LITELLM_MASTER_KEY` is interpolated in no service other than `litellm` and `knowledge`. (test)
  - Across all services the published ports are exactly `127.0.0.1:4000:4000` on `litellm` and `127.0.0.1:8765:8765` on `knowledge`. (test)
  - `git check-ignore` names a rule of the committed `.gitignore` for `knowledge/pdfs/report.pdf`, and `knowledge/pdfs/.gitkeep` is tracked and not ignored. (test)
  - `knowledge/server.py`, read without being imported, passes a `TransportSecuritySettings` with DNS-rebinding protection on, allowed hosts exactly `127.0.0.1:*`, `localhost:*`, `[::1]:*`, and allowed origins exactly `http://127.0.0.1:*`, `http://localhost:*`, `http://[::1]:*`. (test)
  - With `STACK_TESTS` unset, pytest on `tests/stack/test_knowledge_server.py` exits 0, runs no test, and reports as skipped the eight slice-03 tests of the stack-suite contract. (test)
  - With `STACK_TESTS` unset, `uv run --with pytest pytest` exits 0. (command)
- Edge cases:
  - Files: epic 001's `test_ac12` (no mount of the repository root, `.env` or the Docker socket) and `test_ac11` (no `env_file`, no bare pass-through) keep passing.
  - Files: `knowledge/uv.lock` is generated with `uv lock` in `knowledge/`, not written by hand; the root lock is not touched.
  - Live (person): `vectordb` is healthy before it accepts the `knowledge` user's connection on first initialisation; the schema step retries until it connects and never exits on a refused connection.
  - Live (person): a second start runs the schema again without error (all statements `IF NOT EXISTS`).
  - Live (person): `Host: knowledge:8765`, as another container sends it, is refused like any foreign host (ADR 0015).
  - Live (person): port 8765 is already taken on the host; `up` fails naming the port. Report it; the port does not move.
  - Live (person): the image fails to build on Python 3.15. Report it as a block.
- Files expected to change: `knowledge/pyproject.toml`, `knowledge/uv.lock`, `knowledge/Dockerfile`, `knowledge/.dockerignore`, `knowledge/server.py`, `knowledge/pdfs/.gitkeep` (all new), `compose.yaml`, `.gitignore`, `tests/test_proxy_files.py`, `tests/test_knowledge_service_files.py` (new), `tests/stack/conftest.py`, `tests/stack/test_knowledge_server.py` (new)
- Existing tests expected to change:
  - `tests/test_proxy_files.py`: `test_ac7_only_published_port_is_loopback_4000_on_litellm` asserts `127.0.0.1:4000:4000` is the only published port; it is amended to expect exactly that port on `litellm` and `127.0.0.1:8765:8765` on `knowledge` (ADR 0015).
  - `tests/stack/conftest.py`: `stack_up` runs `up -d --build` so a changed image is rebuilt; the `mcp_post` and `mcp` fixtures and `MCP_URL` are added.
- Dependencies to add: `mcp` (2.x; the Streamable HTTP server) and `psycopg` (3, no `binary` extra; the schema and the tools' queries), both in `knowledge/pyproject.toml` and `knowledge/uv.lock` only (ADR 0014)
- Docs to update: none (slice 05)
- Manual checks: none
- Type: feature · Size: M · Risk: high · UI: none · Human step: When the item pauses for you, on the item's branch: (1) run `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v` (it now builds the `knowledge` image; the first build takes minutes); (2) from another device on your LAN, or with `curl` to your Mac's LAN address, try `http://<lan-ip>:8765/mcp` and see the connection refused; (3) run `docker compose restart knowledge` and see in `docker compose logs knowledge` that it starts again with no schema error; (4) merge only if all of that holds, otherwise tell the session what failed, pasting only the pytest summary.

### 04 · PDFs dropped into `knowledge/pdfs/` are embedded and listed over MCP, without duplicates after a restart and despite an embedding outage
- Capability: A PDF copied into `knowledge/pdfs/` appears in the MCP `list` tool (file name, pages, chunks, time) within about a minute, with no restart. A changed PDF is embedded again, a deleted one leaves `list` and the database, one with no text is skipped and logged once. After `docker compose restart` an unchanged PDF keeps its chunk count. While the proxy or Ollama cannot embed, the service keeps running and picks the pending PDF up once embedding works again.
- Covers: Done when 1, 3, 5
- Draft criteria:
  - `knowledge/pyproject.toml` also declares `pypdf`, and `knowledge/uv.lock` locks it. (test)
  - `knowledge/ingest.py` requests embeddings only from `http://litellm:4000/v1/embeddings`, imports no HTTP client outside the standard library, and imports `chunk_pages`, `stable_names`, `reconcile` and `DOCUMENT_PREFIX` from `core`; no file under `knowledge/` names `host.docker.internal` or `11435`. (test)
  - With `STACK_TESTS` unset, pytest on `tests/stack/test_knowledge_ingest.py` exits 0, runs no test, and reports as skipped the six slice-04 tests of the stack-suite contract. (test)
  - With `STACK_TESTS` unset, `uv run --with pytest pytest` exits 0, slice 02's core tests included and unchanged. (command)
- Edge cases:
  - Files: the `list` tool name shadows a Python builtin; it is registered under the name `list` without breaking the module.
  - Live (person): a file still being copied changes size between scans and is not read until two scans agree (ADR 0010).
  - Live (person): the embedding call or a database write fails part-way; the transaction rolls back, nothing of the document is visible in `list`, and the next scan retries. One `failed` line per attempt.
  - Live (person): a returned vector without 768 values fails the document (ADR 0013).
  - Live (person): an encrypted or corrupt PDF is skipped as unreadable, logged once, and not retried until its content changes (A3, ADR 0016).
  - Live (person): a rename is a delete of the old name and an embed of the new one.
  - Live (person): subfolders and non-PDF files in the folder are ignored.
  - Live (person): a PDF deleted while the stack was down is removed at the first scan after the start (A5).
  - Live (person): an unexpected error in one scan is logged and the loop goes on; the thread never ends (ADR 0009).
  - Live (person): the stack test stops `litellm`; it starts it again in a `finally`, and removes every `stack-test-*.pdf` it wrote.
- Files expected to change: `knowledge/ingest.py` (new), `knowledge/server.py`, `knowledge/pyproject.toml`, `knowledge/uv.lock`, `tests/test_knowledge_ingest_files.py` (new), `tests/test_knowledge_service_files.py`, `tests/stack/conftest.py`, `tests/stack/test_knowledge_ingest.py` (new)
- Existing tests expected to change:
  - `tests/stack/conftest.py`: the `drop_pdf` fixture is added.
  - `tests/test_knowledge_service_files.py`: `test_ac1_pyproject_and_lock_declare_mcp_2_and_psycopg` and `test_ac1_edge_lock_is_generated_for_this_project_and_root_untouched` assert the runtime dependencies are exactly `mcp` and `psycopg`; both are amended to expect exactly `mcp`, `psycopg` and `pypdf` (ADR 0016).
- Dependencies to add: `pypdf` (text extraction per page, ADR 0016), in `knowledge/pyproject.toml` and `knowledge/uv.lock` only
- Docs to update: none (slice 05)
- Manual checks: none
- Type: feature · Size: M · Risk: high · UI: none · Human step: When the item pauses for you, on the item's branch: (1) run `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v`; (2) stop your Ollama, copy one of your own text PDFs into `knowledge/pdfs/`, wait a minute: `docker compose ps knowledge` shows it running and `docker compose logs knowledge` shows `failed` lines for it; start Ollama again and see the PDF appear in `list` (for example with the MCP Inspector at `http://127.0.0.1:8765/mcp`) without restarting anything (Done when 5); (3) copy a scanned, image-only PDF and see one `skipped` line and no entry in `list`; (4) merge only if all of that holds, otherwise tell the session what failed.

### 05 · A host MCP client searches the PDFs by meaning and gets file name and page, and the README explains how to run it
- Capability: An MCP client on the host calls `search` with a phrase and gets the closest chunks, each with file name, page, text and distance, closest first; bad arguments and an embedding outage give a tool error while the server keeps running. The README tells a user how to run the knowledge service end to end.
- Covers: Done when 2
- Draft criteria:
  - With `STACK_TESTS` unset, pytest on `tests/stack/test_knowledge_search.py` exits 0, runs no test, and reports as skipped the four slice-05 tests of the stack-suite contract. (test)
  - One `README.md` section says that the embedding model must already be pulled on the user's Ollama at port 11435 (`ollama pull nomic-embed-text`) and that the stack never pulls it, says to drop PDFs into `knowledge/pdfs/`, and gives `http://127.0.0.1:8765/mcp` and `docker compose logs knowledge`. (test)
  - One `README.md` section names `KNOWLEDGE_DB_PASSWORD`, says the volume `knowledge_pgdata` holds the PDF chunks and that `docker compose down -v` deletes it. (test)
  - One `README.md` section says the MCP server has no authentication and is reachable from this machine only, that PDFs without a text layer are skipped (no OCR), and that the stack is set up for Docker Desktop on macOS. (test)
  - With `STACK_TESTS` unset, `uv run --with pytest pytest` exits 0, epic 001's README tests included and unchanged. (command)
- Edge cases:
  - Files: epic 001's README tests keep passing: the README still cites ADRs by existing `docs/adr/` paths and never `decisions.md` or `docs/epics/`.
  - Files: the README's opening line, which says the stack runs three services, now names five.
  - Live (person): a `limit` outside 1 to 20 or an empty `query` is a tool error, not a server error.
  - Live (person): `search` before any PDF is embedded returns an empty list.
  - Live (person): the query is embedded with `search_query: `; stored text and returned text carry no prefix (ADR 0011).
  - Live (person): the stack test stops `litellm`; it starts it again in a `finally`.
- Files expected to change: `knowledge/server.py`, `README.md`, `CLAUDE.md`, `tests/test_knowledge_readme.py` (new), `tests/stack/test_knowledge_search.py` (new)
- Existing tests expected to change: none
- Dependencies to add: none
- Docs to update: `README.md` (everything the criteria name); `CLAUDE.md` (the Stack line names `vectordb` and `knowledge`, `down -v` also deletes `knowledge_pgdata`; a trap: PDFs in `knowledge/pdfs/` are git-ignored and the service is its own `uv` project in `knowledge/`). `docs/architecture.md` is not touched; ship applies the design's change.
- Manual checks: none
- Type: feature · Size: S · Risk: medium · UI: none · Human step: When the item pauses for you, on the item's branch: (1) run `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v`, which now runs every slice's stack tests on the finished stack; (2) connect a real MCP client on the host (for example `claude mcp add --transport http knowledge http://127.0.0.1:8765/mcp`, or the MCP Inspector), call `search` with a phrase from one of your PDFs and see that PDF's name and the right page among the results (Done when 2); (3) follow the README's knowledge section from a `.env` without `KNOWLEDGE_DB_PASSWORD` and see no step missing; (4) run `git status` and see it clean; (5) merge only if all of that holds, otherwise tell the session what failed.

## Test strategy

- **Static tests (pipeline evidence, locked).** `uv run --with pytest pytest` at the root, with PyYAML and the standard library (`tomllib`, `ast`, `subprocess` for `git check-ignore` and for pytest runs of the stack modules). They read `compose.yaml`, `litellm/config.yaml`, `env.example`, `.gitignore`, `README.md` and the files under `knowledge/` without importing the service, and they prove each stack module exists under its contract names and is skipped by default.
- **Unit tests (pipeline evidence, locked).** `tests/test_knowledge_core.py` loads `knowledge/core.py` by path and covers chunking, the PDF-name filter, stability and the reconcile decisions with case lists. This is where the restart-safety and change/delete logic is proven without Docker.
- **Stack suite (a person's evidence, not locked).** `tests/stack/test_vectordb.py`, `test_knowledge_server.py`, `test_knowledge_ingest.py`, `test_knowledge_search.py`, written by the implementer to the contract above, using a standard-library MCP client and generated PDFs. It needs Docker, `.env` and the user's Ollama, so it runs only at each item's pause. Stopping `litellm` stands in for an Ollama outage; the human step of slice 04 stops Ollama itself.
- **Person only.** The LAN refusal from a real second address, the real Ollama outage, a scanned PDF, a real MCP client's `search`, the README walk-through, and LiteLLM's data surviving.
- **No unit tests of `ingest.py` or `server.py`.** Their dependencies are not in the root environment and an item cannot change the check (ADR 0014).

## Risks

- **Live behaviour is not pipeline evidence.** A green item proves files, the core logic and the stack-suite contract. All five Done-when checks rest on a person running the stack suite at each pause and reporting honestly. Ship needs Docker and the user's Ollama to observe them.
- **Four pauses.** Slices 01, 03 and 04 are high risk (a new secret, the schema, the MCP security boundary, data deletion) and slice 05 has a human step; only slice 02 merges on its own. Each pause is a stack run by the user.
- **The generated `knowledge/uv.lock` may be over a thousand lines** (`mcp` pulls in starlette, uvicorn, pydantic, httpx and more). The size estimates (01 about 200, 02 about 290, 03 about 380, 04 about 360, 05 about 250 changed lines) exclude it. The reference does not say whether generated lock files count against the 400-line ceiling; if they do, slices 03 and 04 exceed it and the user must rule.
- **Locking needs PyPI.** The implementers of slices 03 and 04 run `uv lock` in `knowledge/`; without network access on the pipeline machine they stop with `BLOCKED`. A stale lock is caught only when a person builds the image (`uv sync --frozen`).
- **Slice 03 is near the ceiling.** If it overruns, the transport-security criterion and its four stack tests are the part to split into their own slice.
- **The stack tests are written by agents that cannot run them.** The MCP reply format (JSON or `text/event-stream`), the shape of a tool's structured result, and the PDF built with the standard library are the likely faults. Expect fix rounds after the first person's run of slices 03 and 04.
- **The `mcp` 2.3.0 API.** The plan relies on `TransportSecuritySettings`, `allowed_hosts` and `allowed_origins` from the brief's facts; how the 2.x server is constructed (high-level or low-level API) is left to the implementer. The static criterion of slice 03 names the settings, not the constructor.
- **Design gap: a second epic 001 test changes.** The design names only `test_ac7`; adding the embedding alias also breaks `tests/test_claude_setup.py::test_config_maps_each_alias_to_an_anthropic_model_with_the_key`. Slice 01 declares it.
- **ADR 0015 says the `test_ac7` amendment is recorded in `decisions.md` when slice 03 is built.** Workers cannot write `decisions.md`; the session has to record that `test-amendment` (and the one of slice 01).
- **`stack_up` now builds images**, so epic 001's stack tests take longer on the first run after a change.
- **The stack tests touch the user's running stack.** They restart it, stop `litellm` for a while and write `stack-test-*.pdf` into `knowledge/pdfs/`; a run killed half-way can leave `litellm` stopped or a test PDF behind.
- **`.sdlc.json` lists only the root dependency files**, so the pipeline does not guard `knowledge/pyproject.toml` or `knowledge/uv.lock`; the reviewer has to check them against "Dependencies to add" (ADR 0014 notes the user may add them).
- **Search quality is not tested beyond one exact phrase.** Multi-column layouts read poorly with pypdf (ADR 0016), and the user's own PDFs in the folder can crowd the stack test's result; the test uses a unique sentence and accepts it anywhere in the results.
- **Docker Desktop on macOS only (A7).** On Linux `host.docker.internal` does not resolve and slice 01's live test fails; that is out of scope.

<!-- sdlc:built-from {"brief":"25865045791a","design":"2330831f2701"} -->
