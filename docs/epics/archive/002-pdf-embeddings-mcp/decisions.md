# Decisions: PDF embeddings in pgvector, served over MCP

<!-- Append-only. Newest entry last. One "## YYYY-MM-DD · kind" heading per entry; kind is one of steering, replan, block-answer, follow-up, test-amendment, retro. steering is a decision you made before the spec merged; replan is a change to a merged spec. Cite a brief assumption by its id, as in A5. -->

## 2026-11-28 · steering

The MCP server keeps the Host-header check (DNS-rebinding protection) on, although it listens on 0.0.0.0 inside the container: "Yes, add the Host-header check to ADR 0015." The drift between the code and ADR 0002, ADR 0003 and docs/architecture.md is fixed separately on main, not in this epic.

## 2026-11-28 · steering

The MCP server's Host-header check also allows the loopback origins: `allowed_origins` is `http://127.0.0.1:*`, `http://localhost:*` and `http://[::1]:*`, the same as the SDK's own loopback default, so a browser-based MCP client on localhost works and pages from any other site are refused. The user chose "Loopback origins" over refusing every request that carries an `Origin` header (ADR 0015).

## 2026-11-28 · steering

Generated lock files (`knowledge/uv.lock`) do not count against the 400-line size ceiling, so slices 03 and 04 stay as planned. Slice 02 (the standard-library knowledge core) stays a slice of its own rather than being folded into slice 04: "go, keep slice 02, lock files don't count."

## 2026-11-28 · replan

Item 04 now also amends two of item 03's locked tests in `tests/test_knowledge_service_files.py`: `test_ac1_pyproject_and_lock_declare_mcp_2_and_psycopg` and `test_ac1_edge_lock_is_generated_for_this_project_and_root_untouched`. Both expect the runtime dependencies to be exactly `mcp`, `psycopg` and `pypdf`.
Why: item 03 pinned the dependencies to exactly `mcp` and `psycopg`, item 04 adds `pypdf` (ADR 0016), and the plan did not declare this amendment. Without it, item 04's AC1 and AC4 cannot both pass, and `sdlc-check-locks` refuses the change. The user's answer was "yes, amend them to mcp, psycopg and pypdf".
Rejected: putting `pypdf` in an optional or dev group to slip past the item 03 tests, because it would hide a runtime dependency. Also rejected: loosening item 03's tests to "at least" these packages, because that weakens a check the user did not ask to weaken.

## 2026-11-28 · block-answer
<!-- sdlc:entry block-answer 002/01 1 -->
Item 002/01 (pull request #17) stopped on a question from the implementer:

> the implementer stopped without finishing; it may have reached its turn limit. Its last words: Not checked: the live behaviour of all six stack tests, which the human step covers with Ollama on port 11435.

**Answer from the user:**

> have it check again


## 2026-11-28 · block-answer
<!-- sdlc:entry block-answer 002/02 1 -->
Item 002/02 (pull request #18) stopped on a question from the implementer:

> the implementer stopped without finishing; it may have reached its turn limit. Its last words: I skipped anything beyond the item. The only risk is `is_pdf_name`, which treats a name with a backslash as non-top-level, even though a backslash is legal in a Linux filename.

**Answer from the user:**

> check again


## 2026-11-28 · follow-up
<!-- sdlc:entry follow-up 002/04 1 -->
From item 002/04 (pull request #23): Keep the skipped (name, hash) pairs across restarts if "logged once per name and hash" is meant to hold after a restart too.

## 2026-11-28 · retro
<!-- sdlc:entry retro 541657c -->
Every item is merged into `epic/002-pdf-embeddings-mcp`. What the verifier saw for each "Done when" check, at `541657c`:

- **D1** With the stack up and the user's Ollama running with the model, a PDF copied into `knowledge/pdfs/` appears in the MCP `list` tool without a restart of the stack.
  - pass: The stack was up and the user's Ollama tunnel was working. I copied a one-page generated PDF (zebra-d1.pdf, a sentence about a purple walrus and an Antarctic bakery) into knowledge/pdfs/ with no stack restart. I called the MCP `list` tool over Streamable HTTP at http://127.0.0.1:8765/mcp using curl and JSON-RPC. After about 20 seconds it listed zebra-d1.pdf with pages=1 and chunks=1, next to the existing FundamentalsOfDataVisualization.pdf (389 pages, 547 chunks).
- **D2** An MCP client on the host that calls `search` with a phrase from an ingested PDF gets a chunk of that PDF among the results, showing the file name and page number.
  - pass: I called `search` with 'purple walrus lighthouse inventory bakery' and limit 3. The first result was file_name zebra-d1.pdf, page 1, with the full sentence as text and distance about 0.186. The other results came from the big PDF, each with file_name, page, text and distance. A second search, 'what is a histogram', returned FundamentalsOfDataVisualization.pdf page 77, the histogram passage, first.
- **D3** After `docker compose restart`, the number of stored chunks for an already-ingested, unchanged PDF is the same as before.
  - pass: I ran `docker compose restart` and waited 25 seconds. `list` then showed the same chunk counts as before (547 for the big PDF, 1 for zebra-d1.pdf). The embedded_at timestamps were unchanged too, so nothing was re-embedded and nothing was duplicated.
- **D4** A connection to the MCP port from an address other than `127.0.0.1` is refused.
  - pass: `docker compose port` shows the MCP port published as 127.0.0.1:8765 only. A request to port 8765 on the host's LAN address (curl to http://<the host's LAN address>:8765/mcp) failed to connect straight away, with HTTP code 000 and 'Couldn't connect to server'. The same port on 127.0.0.1 answered (a bare POST returned 400, and the proper MCP calls returned 200).
- **D5** While the user's Ollama is stopped, the service keeps running. A PDF added during that time shows up in `list` once Ollama is back, without a restart.
  - pass: I killed the user's Ollama tunnel, and port 11435 stopped answering (curl code 000). I then copied yak-d5.pdf (a sentence about pangolins and a trampoline treaty) into knowledge/pdfs/. After 25 seconds the knowledge container was still Up, and the logs showed repeated 'failed yak-d5.pdf: HTTPError' lines. MCP still answered, and `list` did not yet include yak-d5.pdf. After I restarted the tunnel and waited about 45 seconds without touching the stack, the log showed 'embedded yak-d5.pdf (1 pages, 1 chunks)'. `list` then included yak-d5.pdf.

| Item | Fix rounds | Questions | Findings (80+) | Test amendments | Paused for you |
| --- | --- | --- | --- | --- | --- |
| 002/01 The proxy embeds text with `nomic-embed-text` and the stack runs a separate pgvector database | 1 (observations 1) | 1 | 3 (0) | 0 | yes |
| 002/02 The knowledge core chunks page text and decides what to embed, delete or leave | 0 | 1 | 0 (0) | 0 | no |
| 002/03 The knowledge service runs in the stack, creates its schema and answers MCP on host loopback only, refusing foreign Host and Origin headers | 0 | 0 | 2 (0) | 0 | yes |
| 002/04 PDFs dropped into `knowledge/pdfs/` are embedded and listed over MCP, without duplicates after a restart and despite an embedding outage | 2 (review 2) | 0 | 5 (4) | 0 | yes |
| 002/05 A host MCP client searches the PDFs by meaning and gets file name and page, and the README explains how to run it | 1 (review 1) | 0 | 4 (1) | 0 | yes |

| Measure | Value |
| --- | --- |
| Items | 5 |
| Items that needed rework | 3 (60%) |
| Fix rounds | 4 |
| Questions that stopped an item | 2 |
| Items you merged yourself | 4 |
| Review findings, of which at confidence 80 or more | 14, 5 |
| Test amendments | 0 |
| Items with no failed check on GitHub | 5 of 5 |
| Items from your review of the epic | 0 |
| Spec pull requests after the first | 1 |
| Worker time: test author, implementer, reviewer, verifier | 17.9 min, 14.1 min, 25.5 min, 0.7 min |
