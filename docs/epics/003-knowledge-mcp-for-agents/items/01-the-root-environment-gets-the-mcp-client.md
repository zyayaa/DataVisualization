---
id: 003/01
title: The root environment gets the MCP client of `langchain` and requires Python 3.15
type: task
size: S
risk: medium
ui: none
hitl: false
---
## Context
After `uv sync`, code and tests in the root project must be able to load the tools of an MCP server as LangChain tools with `langchain.mcp.MCPAdapter`. The old `langchain-mcp-adapters` cannot be installed next to `mcp` 2.x, so the root project takes the `mcp` extra of `langchain` (ADR 0020). The project also declares Python `>=3.15` and its lock is resolved for that only (ADR 0021). Later items of the epic (02 to 05) rest on this client.
## Acceptance criteria
- AC1: Given the root `pyproject.toml` When it is parsed Then it declares `requires-python = ">=3.15"` and the dependency `langchain` with the extra `mcp` and a version constraint that admits 1.5.2 and refuses 1.5.1, it names neither `mcp` nor `fastmcp`, and it names none of `psycopg`, `pypdf` or the other dependencies of the knowledge service  — check: test
- AC2: Given the root `uv.lock` When it is parsed Then it is resolved for `requires-python = ">=3.15"`, holds exactly one `langchain` entry at version 1.5.2 or later, and locks `fastmcp` and `mcp` at 2.x  — check: test
- AC3: Given the root environment and a stand-in MCP server that the test starts itself on loopback When the real `langchain.mcp.MCPAdapter` lists its tools and the test calls one Then the tool is listed and the call returns the server's text, and nothing outside loopback is contacted  — check: test
- AC4: Given the whole change When `uv run --with pytest pytest` runs Then it exits 0, with only the declared test amended  — check: command
## Edge cases
- `uv.lock` is written by `uv lock` without `--upgrade`, never by hand; versions already locked for Python 3.15 stay where the resolver allows it.
- `knowledge/pyproject.toml` and `knowledge/uv.lock` are not touched (ADR 0014).
- The amended test keeps every other assertion: the root `pyproject.toml` names none of `mcp`, `psycopg`, `pypdf`, and the root lock locks neither `psycopg`, `psycopg-binary` nor `pypdf`.
- The `dev` dependency group (`types-docker`) stays.
- `uv lock` needs PyPI. Without it the implementer stops with `BLOCKED`.
- The stand-in server of AC3 is an `mcp.server.mcpserver.MCPServer` built by the test; if handing it to the adapter in-process does not work, the test serves it on a free loopback port.
## Out of scope
- Any use of the adapter in `src/` (item 02 writes `src/tools/knowledge.py`).
- Any change to the knowledge service, its lock or its tests other than the one declared below.
- Recording the test amendment in `decisions.md` (the session does it; workers cannot).
## Technical notes
Interfaces/contracts: `langchain[mcp]>=1.5.2` in `[project].dependencies`; `requires-python = ">=3.15"`; `from langchain.mcp import MCPAdapter` (`await adapter.list_tools()` returns LangChain tools). The new test file reads both files with `tomllib` and `packaging`; it needs no new dependency.
Files expected to change: `pyproject.toml`, `uv.lock`, `tests/test_knowledge_service_files.py`, `tests/test_root_project_files.py` (new)
Existing tests expected to change: `tests/test_knowledge_service_files.py`: `test_ac1_edge_lock_is_generated_for_this_project_and_root_untouched` ends by asserting that the root `uv.lock` locks none of `mcp`, `psycopg`, `pypdf`, `psycopg-binary`. `langchain[mcp]` brings `mcp` into the root lock (design, "Dependencies"), so `mcp` leaves that one set; nothing else in the test changes.
Dependencies to add: the `mcp` extra of `langchain` (`langchain[mcp]>=1.5.2`, ADR 0020); it brings `fastmcp` and `mcp` 2.x into `uv.lock`. `requires-python` becomes `>=3.15` in the same change (ADR 0021).
Docs to update: none (`CLAUDE.md` already says `>=3.15`)
## Manual checks
none (no step needs the running stack)

<!-- sdlc:built-from {"slice":"00955ca6c46e"} -->
