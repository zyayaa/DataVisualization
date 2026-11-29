# Decisions: The developer agent consults the knowledge MCP

<!-- Append-only. Newest entry last. One "## YYYY-MM-DD · kind" heading per entry; kind is one of steering, replan, block-answer, follow-up, test-amendment, retro. steering is a decision you made before the spec merged; replan is a change to a merged spec. Cite a brief assumption by its id, as in A5. -->

## 2026-11-29 · follow-up
<!-- sdlc:entry follow-up 003/02 1 -->
From item 003/02 (pull request #30): `langchain.mcp` emits a `LangChainBetaWarning` on import. It is harmless here, but a later item may want to silence it.

## 2026-11-29 · block-answer
<!-- sdlc:entry block-answer 003/05 1 -->
Item 003/05 (pull request #33) stopped on a question from the test-author:

> AC1 says the output "ends with" the INFO line, but that line prints before the tenth review message — can AC1 instead require the INFO line exactly once, between the ninth and tenth review messages, with only the tenth review message after it, as the test now asserts?

**Answer from the user:**

> yes


## 2026-11-29 · block-answer
<!-- sdlc:entry block-answer 003/07 1 -->
Item 003/07 (pull request #35) stopped on a question from the test-author:

> AC2's run (eight tool calls per round, approval on the third review) takes 54 graph steps, under today's `recursion_limit=100`, so its test passes before any change. May AC2 be a guard that passes now (its check changed from `test`), or do you want it reworded?

**Answer from the user:**

> yes, keep AC2 as a guard


## 2026-11-29 · follow-up
<!-- sdlc:entry follow-up 003/07 1 -->
From item 003/07 (pull request #35): `docs/architecture.md` line 33 and `docs/epics/003-knowledge-mcp-for-agents/design.md` (lines 77 and 125) still say `recursion_limit=100`. They are not in this item's scope, so they need a docs update when the epic ships.

## 2026-11-29 · follow-up
<!-- sdlc:entry follow-up 003/07 2 -->
From item 003/07 (pull request #35): The item's manual check (one run with the stack up, ending at `Try 10/10`) was not run here; it needs Docker, the knowledge server and a model.

## 2026-11-29 · retro
<!-- sdlc:entry retro be3a5c8 -->
Every item is merged into `epic/003-knowledge-mcp-for-agents`. What the verifier saw for each "Done when" check, at `be3a5c8`:

- **D1** With the stack up and at least one PDF ingested, a run of `uv run python src/main.py` prints a knowledge `search` call by the developer and its result, with file name and page.
  - pass: With the stack up and FundamentalsOfDataVisualization.pdf ingested (389 pages, 547 chunks), I ran `uv run python src/main.py`. The printed output showed the developer's AI message calling `list` and three `search` calls. One query was 'choosing a chart type for time series trends' with limit 3. The Tool Message results were JSON rows with file_name 'FundamentalsOfDataVisualization.pdf', page numbers (162, 8, 151, 64, 289 and others), text and distance. The run exited with code 0.
- **D2** With `knowledge` stopped (`docker compose stop knowledge`), the agent prints one warning that names the MCP URL it tried and still runs through the developer and the reviewer to the end.
  - pass: I ran `docker compose stop knowledge`, then `uv run python src/main.py`. It printed one line: '[WARNING] Knowledge MCP server not reachable at http://127.0.0.1:8765/mcp (RuntimeError); running without the knowledge tools.' The run then went through the developer and reviewer for 10 review rounds (11 Human Message blocks) and ended with exit code 0. No search or list calls were made.
- **D3** When a knowledge call fails during a run (for example Ollama stopped, so `search` returns an embedding-service error), the run does not crash: the developer receives the error as that tool's result and goes on.
  - pass: I could not stop Ollama (the host port 11435 is an SSH tunnel, and I did not kill it), so I ran `docker compose stop vectordb` to make knowledge calls fail, then ran main.py. The developer called `list` and two `search`. Each Tool Message returned 'The knowledge server did not answer (TimeoutError). Continue without it.'. The developer replied that the server timed out on all three calls and that it would continue with the fixed rules and not retry. It wrote its chart script and the run kept going with no crash. I killed it after that point, so it did not run to the end. I then restarted vectordb.
- **D4** The developer's final summary names the PDF file and page of each guideline it took from the knowledge.
  - pass: In the full run for D1 the developer's final summary (round 10) had a 'Guidelines applied (FundamentalsOfDataVisualization.pdf ...)' section. It named pages 151, 64, 289 and 162, each with the guideline it took from that page. It said 'no new searches this round'.
- **D5** The developer keeps its three sandbox tools, the Reviewer has no knowledge tools, and the review loop still ends on approval or after ten reviews.
  - pass: In the full run the developer called list_workspace_files, save_python_script and execute_command, alongside the knowledge list and search. The reviewer's turns appear only as Human Message blocks with visual-review feedback, and no knowledge call came from the reviewer. The loop produced 11 Human Message blocks: the request plus 10 reviews. The last said 'Visual Review failed - Try 10/10' and '[INFO] Maximum visual review attempts reached. Ending process.' The process then exited 0. The D2 run also ended after 10 reviews.
- **D6** With the MCP URL variable set to an address where no server listens, the agent's warning names that address, so the variable is the URL it actually uses.
  - pass: I ran `KNOWLEDGE_MCP_URL=http://127.0.0.1:9999/mcp uv run python src/main.py`, with nothing listening on port 9999. It printed '[WARNING] Knowledge MCP server not reachable at http://127.0.0.1:9999/mcp (RuntimeError); running without the knowledge tools.' The developer then started working. I stopped the run with a 40 s timeout after that.

| Item | Fix rounds | Questions | Findings (80+) | Test amendments | Paused for you |
| --- | --- | --- | --- | --- | --- |
| 003/01 The root environment gets the MCP client of `langchain` and requires Python 3.15 | 0 | 0 | 0 (0) | 0 | no |
| 003/02 `load_knowledge_tools` finds `search` and `list` once at startup, or warns and returns nothing | 0 | 0 | 0 (0) | 0 | no |
| 003/03 A knowledge tool call returns plain text, and every failure comes back as an error result | 0 | 0 | 0 (0) | 0 | no |
| 003/04 The developer takes the knowledge tools and is told to consult the PDFs and cite file and page | 0 | 0 | 0 (0) | 0 | no |
| 003/05 The agent loads the knowledge tools at startup from `KNOWLEDGE_MCP_URL`, runs asynchronously, and still runs when the server is down | 0 | 1 | 1 (0) | 0 | yes |
| 003/06 The README and `CLAUDE.md` say how to run the agent with the knowledge server | 0 | 0 | 0 (0) | 0 | no |
| 003/07 A run with knowledge calls still ends on approval or after ten reviews (from your review) | 0 | 1 | 1 (0) | 0 | no |

| Measure | Value |
| --- | --- |
| Items | 7 |
| Items that needed rework | 0 (0%) |
| Fix rounds | 0 |
| Questions that stopped an item | 2 |
| Items you merged yourself | 1 |
| Review findings, of which at confidence 80 or more | 2, 0 |
| Test amendments | 0 |
| Items with no failed check on GitHub | 7 of 7 |
| Items from your review of the epic | 1 |
| Spec pull requests after the first | 0 |
| Worker time: test author, implementer, reviewer, verifier | 19.5 min, 9 min, 8.3 min, 8.2 min |
