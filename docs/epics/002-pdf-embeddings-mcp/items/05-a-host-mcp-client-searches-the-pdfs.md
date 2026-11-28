---
id: 002/05
title: A host MCP client searches the PDFs by meaning and gets file name and page, and the README explains how to run it
type: feature
size: S
risk: medium
ui: none
hitl: true
---
## Context
Adds the MCP `search` tool and the README. A client on the host calls `search` with a phrase and gets the closest chunks, each with file name, page, text and distance, closest first (Done when 2). Bad arguments and an embedding outage give a tool error while the server keeps running. The README tells a user how to run the knowledge service end to end, and `CLAUDE.md` is brought up to date. It builds on items 01 to 04: the alias, the stored chunks and the running server.
## Acceptance criteria
- AC1: Given `STACK_TESTS` is unset When pytest runs `tests/stack/test_knowledge_search.py` Then it exits 0, runs no test, and reports as skipped the four tests `test_mcp_offers_search_and_list`, `test_search_finds_the_page_of_a_phrase`, `test_search_rejects_bad_arguments` and `test_search_during_embedding_outage_is_a_tool_error`  — check: test
- AC2: Given `README.md` When it is read Then one section says the embedding model must already be pulled on the user's Ollama at port 11435 (`ollama pull nomic-embed-text`) and that the stack never pulls it, says to drop PDFs into `knowledge/pdfs/`, and gives `http://127.0.0.1:8765/mcp` and `docker compose logs knowledge`  — check: test
- AC3: Given `README.md` When it is read Then one section names `KNOWLEDGE_DB_PASSWORD`, says the volume `knowledge_pgdata` holds the PDF chunks and that `docker compose down -v` deletes it  — check: test
- AC4: Given `README.md` When it is read Then one section says the MCP server has no authentication and is reachable from this machine only, that PDFs without a text layer are skipped (no OCR), and that the stack is set up for Docker Desktop on macOS  — check: test
- AC5: Given `STACK_TESTS` is unset When `uv run --with pytest pytest` runs Then it exits 0, with epic 001's README tests included and unchanged  — check: command
## Edge cases
- Epic 001's README tests keep passing: the README still cites ADRs by existing `docs/adr/` paths and never `decisions.md` or `docs/epics/`.
- The README's opening line, which says the stack runs three services, now names five.
- Live (person): a `limit` outside 1 to 20 or an empty `query` is a tool error, not a server error.
- Live (person): `search` before any PDF is embedded returns an empty list.
- Live (person): the query is embedded with `search_query: `; stored text and returned text carry no prefix (ADR 0011).
- Live (person): with the proxy or Ollama down, `search` returns a tool error naming the embedding service, and the server keeps running.
- Live (person): the stack test stops `litellm` and starts it again in a `finally`.
## Out of scope
- Connecting the LangGraph agent (`src/main.py`) to the MCP server (a later epic).
- Reranking, hybrid or keyword search, and any search-quality tuning.
- Authentication, LAN access, OCR, other file types.
- `docs/architecture.md`: ship applies the design's change, not this item.
## Technical notes
Interfaces/contracts: tool `search` in `server.py`. Input `query: str` (non-empty) and `limit: int = 5` (1 to 20; anything else is a tool error). The query is embedded as `QUERY_PREFIX + query` through `POST http://litellm:4000/v1/embeddings` (same call as item 04's, standard library). Output, closest first by pgvector cosine distance (`<=>`): a list of `{"file_name": str, "page": int, "text": str, "distance": float}`, `page` 1-based. If the embedding service cannot be reached or fails, the tool raises a tool error whose text names the embedding service. Each tool opens its own short connection.
Stack tests in `tests/stack/test_knowledge_search.py` follow the plan's slice 05 rows: `tools()` is exactly `{"search", "list"}`; for a dropped PDF whose page 2 holds a unique sentence, `search` with that sentence returns an entry with that `file_name` and `page` 2 among its results, with the four keys and ascending `distance`; `limit` 1 gives at most one result and `limit` 0, `limit` 21 and an empty `query` each give a tool error; with `litellm` stopped, `search` gives a tool error naming the embedding service and `knowledge` keeps running, and `litellm` is started again even on failure. They are not locked.
`CLAUDE.md` changes: the Stack line names `vectordb` and `knowledge`, and says `down -v` also deletes `knowledge_pgdata`; a trap says PDFs in `knowledge/pdfs/` are git-ignored and the service is its own `uv` project in `knowledge/`.
Files expected to change: `knowledge/server.py`, `README.md`, `CLAUDE.md`, `tests/test_knowledge_readme.py` (new), `tests/stack/test_knowledge_search.py` (new)
Existing tests expected to change: none
Dependencies to add: none
Docs to update: `README.md` (everything the criteria name); `CLAUDE.md` (as above). `docs/architecture.md` is not touched.
## Manual checks
none (what needs the running stack is the human step)
## Human step
When the item pauses for you, on the item's branch: (1) run `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v`, which now runs every item's stack tests on the finished stack; (2) connect a real MCP client on the host (for example `claude mcp add --transport http knowledge http://127.0.0.1:8765/mcp`, or the MCP Inspector), call `search` with a phrase from one of your PDFs and see that PDF's name and the right page among the results (Done when 2); (3) follow the README's knowledge section from a `.env` without `KNOWLEDGE_DB_PASSWORD` and see no step missing; (4) run `git status` and see it clean; (5) merge only if all of that holds, otherwise tell the session what failed.

<!-- sdlc:built-from {"slice":"cf92591de992"} -->
