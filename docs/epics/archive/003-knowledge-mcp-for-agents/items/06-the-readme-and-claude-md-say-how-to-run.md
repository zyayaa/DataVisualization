---
id: 003/06
title: The README and `CLAUDE.md` say how to run the agent with the knowledge server
type: task
size: S
risk: low
ui: none
hitl: false
---
## Context
A reader of the README must know how to run the agent, which two optional variables it reads and their defaults, what happens when the knowledge server is down, and that PDF text found by `search` is sent to Anthropic. `CLAUDE.md` gets the matching run line and traps. This is the brief's in-scope README update; `docs/architecture.md` is not touched here, because ship applies the design's change to it.
## Acceptance criteria
- AC1: Given `README.md` When it is read Then one section says how to run the agent: `uv run python src/main.py` from the repository root, with the stack started by `docker compose up -d`  — check: test
- AC2: Given `README.md` When it is read Then one section names `KNOWLEDGE_MCP_URL` with its default `http://127.0.0.1:8765/mcp` and `LITELLM_BASE_URL` with its default `http://localhost:4000/v1`, says both are optional, and says that `KNOWLEDGE_MCP_URL` is read by the agent on the host while `KNOWLEDGE_EMBEDDINGS_URL` is read in the `knowledge` container  — check: test
- AC3: Given `README.md` When it is read Then one section says that when the knowledge server cannot be reached at startup, the agent prints a warning that names the URL and runs without the knowledge tools  — check: test
- AC4: Given `README.md` When it is read Then one section says that the text of the PDF chunks `search` finds, and the file names `list` returns, are sent to Anthropic through the proxy  — check: test
- AC5: Given the whole change When `uv run --with pytest pytest` runs Then it exits 0, the README tests of epics 001 and 002 included and unchanged  — check: command
## Edge cases
- The README still cites ADRs by existing `docs/adr/` paths and never `decisions.md` or `docs/epics/` (epic 001's edge test).
- The README's opening line still names the five services (epic 002's edge test); the agent is not a service.
- The knowledge section keeps `http://127.0.0.1:8765/mcp`, the Ollama step and `docker compose logs knowledge` in one section (epic 002's `test_ac2`).
- The README says the server is checked once, at startup, and that a call that fails later is reported to the developer, without promising a reconnect.
- Patterns in the new test are case-insensitive over collapsed whitespace, so a reflow of the README does not break it.
## Out of scope
- Any code, `env.example` (item 05) and `docs/architecture.md` (ship).
- Documenting the Reviewer beyond what the README says today.
## Technical notes
Interfaces/contracts: none (documentation only; the new test reads `README.md` as text).
`CLAUDE.md` changes: the Run line names the two optional variables; traps added: the knowledge tools are asynchronous, so the graph runs through `astream`; a static test that imports `agents.developer` replaces `docker.from_env` first; `tests/stack/test_agent_knowledge.py` is a full paid agent run.
Files expected to change: `README.md`, `CLAUDE.md`, `tests/test_agent_readme.py` (new)
Existing tests expected to change: none
Dependencies to add: none
Docs to update: `README.md` (everything the criteria name); `CLAUDE.md` (as above). `docs/architecture.md` is not touched.
## Manual checks
none (no step needs the running stack)

<!-- sdlc:built-from {"slice":"f43b98bdf792"} -->
