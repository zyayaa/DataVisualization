---
id: 002/04
title: PDFs dropped into `knowledge/pdfs/` are embedded and listed over MCP, without duplicates after a restart and despite an embedding outage
type: feature
size: M
risk: high
ui: none
hitl: true
---
## Context
Adds `knowledge/ingest.py` and the MCP `list` tool. A PDF copied into `knowledge/pdfs/` is extracted with pypdf, chunked with item 02's `core.py`, embedded through the proxy and stored, and appears in `list` (file name, pages, chunks, time) within about a minute with no restart (Done when 1). A changed PDF is embedded again, a deleted one leaves `list` and the database, one with no text is skipped and logged once. After `docker compose restart` an unchanged PDF keeps its chunk count (Done when 3). While the proxy or Ollama cannot embed, the service keeps running and picks the PDF up when embedding works again (Done when 5). High risk: it deletes data. It builds on items 01 (alias), 02 (`core.py`) and 03 (service, schema, server).
## Acceptance criteria
- AC1: Given `knowledge/pyproject.toml` and `knowledge/uv.lock` When they are parsed Then `pypdf` is among the declared dependencies and the lock locks it  — check: test
- AC2: Given `knowledge/ingest.py` and the files under `knowledge/` When they are read as text Then `ingest.py` requests embeddings only from `http://litellm:4000/v1/embeddings`, imports no HTTP client outside the standard library, imports `chunk_pages`, `stable_names`, `reconcile` and `DOCUMENT_PREFIX` from `core`, and no file under `knowledge/` names `host.docker.internal` or `11435`  — check: test
- AC3: Given `STACK_TESTS` is unset When pytest runs `tests/stack/test_knowledge_ingest.py` Then it exits 0, runs no test, and reports as skipped the six tests `test_copied_pdf_appears_in_list`, `test_changed_pdf_is_embedded_again`, `test_deleted_pdf_leaves_list_and_database`, `test_pdf_without_text_is_skipped`, `test_restart_keeps_chunk_count` and `test_embedding_outage_is_retried`  — check: test
- AC4: Given `STACK_TESTS` is unset When `uv run --with pytest pytest` runs Then it exits 0, with item 02's core tests included and unchanged  — check: command
## Edge cases
- The `list` tool name shadows a Python builtin; it is registered under the name `list` without breaking the module.
- `knowledge/uv.lock` is regenerated with `uv lock` in `knowledge/`, never by hand; it does not count against the 400-line size ceiling (user decision, `decisions.md`). If `uv lock` cannot reach PyPI, stop and report `BLOCKED`.
- Live (person): a file still being copied changes size between scans and is not read until two scans agree (ADR 0010).
- Live (person): the embedding call or a database write fails part-way; the transaction rolls back, nothing of the document is visible in `list`, and the next scan retries. One `failed` line per attempt.
- Live (person): a returned vector without 768 values fails the document (ADR 0013).
- Live (person): an encrypted or corrupt PDF is skipped as unreadable, logged once, and not retried until its content changes (A3, ADR 0016).
- Live (person): a PDF with pages but no text (a document with no chunks) is skipped, logged once per name and hash, and never listed.
- Live (person): a rename is a delete of the old name and an embed of the new one.
- Live (person): subfolders and non-PDF files in the folder are ignored.
- Live (person): a PDF deleted while the stack was down is removed at the first scan after the start (A5).
- Live (person): an unexpected error in one scan is logged and the loop goes on; the thread never ends (ADR 0009).
- Live (person): the stack test stops `litellm` and starts it again in a `finally`, and removes every `stack-test-*.pdf` it wrote.
## Out of scope
- The `search` tool and the README (item 05).
- OCR, other file types, and any trigger of ingestion through MCP.
- Changes to the schema, the transport security or the Compose file beyond what item 03 set.
## Technical notes
Interfaces/contracts: `ingest.py` polls `/pdfs` every 5 seconds, considers only top-level regular files for which `is_pdf_name` is true, caches `(size, mtime_ns)` per name and hashes (SHA-256) only stable names, then applies `reconcile` against `documents`. For each name to embed it extracts text per page with pypdf, cuts it with `chunk_pages`, and calls `POST http://litellm:4000/v1/embeddings` with the standard library, `Authorization: Bearer $LITELLM_MASTER_KEY`, body `{"model": "nomic-embed-text", "input": DOCUMENT_PREFIX + chunk}`, one chunk per request. A vector whose length is not `EMBEDDING_DIM` fails the document. Writes happen in one transaction: delete the old row (chunks cascade), insert the document and all chunks (`text` without the prefix; vectors sent as `'[…]'::vector`). Deleted names are removed with their chunks. `server.py` starts the loop in a daemon thread and registers the tool `list` with no input, output a list ordered by `file_name` of `{"file_name": str, "pages": int, "chunks": int, "embedded_at": str}` (ISO 8601), only for finished documents. Log lines, one per event on stdout, never a key, password or chunk text: `embedded <file_name> (<pages> pages, <chunks> chunks)`, `deleted <file_name>`, `skipped <file_name>: <reason>` (once per name and hash), `failed <file_name>: <reason>` (retried at the next scan).
Stack-suite fixture added to `tests/stack/conftest.py`: `drop_pdf(lines: list[str]) -> str` writes a PDF built with the standard library (one line of text per page; `""` is a page with no text) as `knowledge/pdfs/stack-test-<uuid>.pdf`, returns its name and removes it at teardown. Stack tests in `tests/stack/test_knowledge_ingest.py` follow the plan's slice 04 rows (2-page PDF listed within 120 s with `pages` 2, `chunks` at least 2 and an ISO 8601 `embedded_at`; 3-page overwrite gives `pages` 3 and a later `embedded_at`; deletion leaves `list` within 60 s and no row in `documents` or `chunks`; empty-page PDF not listed after 30 s with exactly one `skipped <name>` line; restart keeps the chunk count; with `litellm` stopped the PDF is not listed after 30 s, `knowledge` still runs, a `failed <name>` line is logged, and it is listed within 120 s after `litellm` starts again). They are not locked and use no `.env` value.
Files expected to change: `knowledge/ingest.py` (new), `knowledge/server.py`, `knowledge/pyproject.toml`, `knowledge/uv.lock`, `tests/test_knowledge_ingest_files.py` (new), `tests/test_knowledge_service_files.py`, `tests/stack/conftest.py`, `tests/stack/test_knowledge_ingest.py` (new)
Existing tests expected to change:
- `tests/stack/conftest.py`: the `drop_pdf` fixture is added; no existing fixture changes.
- `tests/test_knowledge_service_files.py`: `test_ac1_pyproject_and_lock_declare_mcp_2_and_psycopg` and `test_ac1_edge_lock_is_generated_for_this_project_and_root_untouched` (item 03) assert the runtime dependencies are exactly `mcp` and `psycopg`. Both are amended to expect exactly `mcp`, `psycopg` and `pypdf` (ADR 0016), as the user decided (replan entry in `decisions.md`).
Dependencies to add: `pypdf` (text extraction per page, ADR 0016), in `knowledge/pyproject.toml` and `knowledge/uv.lock` only.
Docs to update: none (item 05)
## Manual checks
none (what needs the running stack is the human step)
## Human step
When the item pauses for you, on the item's branch: (1) run `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v`; (2) stop your Ollama, copy one of your own text PDFs into `knowledge/pdfs/`, wait a minute: `docker compose ps knowledge` shows it running and `docker compose logs knowledge` shows `failed` lines for it; start Ollama again and see the PDF appear in `list` (for example with the MCP Inspector at `http://127.0.0.1:8765/mcp`) without restarting anything (Done when 5); (3) copy a scanned, image-only PDF and see one `skipped` line and no entry in `list`; (4) merge only if all of that holds, otherwise tell the session what failed.

<!-- sdlc:built-from {"slice":"ba00356dfcbc"} -->
