---
id: 003/02
title: "`load_knowledge_tools` finds `search` and `list` once at startup, or warns and returns nothing"
type: feature
size: S
risk: medium
ui: none
hitl: false
---
## Context
A caller awaits `load_knowledge_tools(url)` and gets the knowledge server's `search` and `list` as LangChain tools. When they cannot be loaded, the caller gets an empty list and one warning line that names the URL it tried, never an exception. This is the startup check of ADR 0023 and covers the module-level part of the brief's checks 2 and 6. Wrapping of call results is item 03.
## Acceptance criteria
- AC1: Given a URL whose tools cannot be loaded When `load_knowledge_tools(url)` is awaited Then it returns `[]`, raises nothing, and prints to standard output exactly one line, `[WARNING] Knowledge MCP server not reachable at <url> (<exception type>); running without the knowledge tools.`, with the URL it was given  — check: test
  | situation | `<exception type>` |
  | --- | --- |
  | a loopback URL where nothing listens, through the real adapter | any type |
  | `not a url` | `ValueError` |
  | `ftp://127.0.0.1/mcp` | `ValueError` |
  | discovery raises `RuntimeError` | `RuntimeError` |
  | discovery does not finish within `DISCOVERY_TIMEOUT_S` | `TimeoutError` |
  | a server that lists only a tool named `other` | any type |
- AC2: Given a server that answers When `load_knowledge_tools` is awaited Then it returns only the tools named in `KNOWLEDGE_TOOL_NAMES` and prints nothing  — check: test
  | server lists | returned |
  | --- | --- |
  | `search`, `list`, `other` | `search`, `list` |
  | `search` | `search` |
- AC3: Given a server whose `search` takes `query: str` and `limit: int = 5` and whose `list` takes nothing When the tools are loaded Then each has the name, description and argument schema the server gave: `search` a required string `query` and an integer `limit` with default 5, `list` no argument  — check: test
- AC4: Given the repository source When `src/` is inspected and `tools.knowledge` is imported while `docker.from_env` raises Then `src/tools/knowledge.py` is the only file under `src/` that imports `langchain.mcp`, it imports nothing from `tools.sandbox`, `agents` or `main`, and the import succeeds  — check: test
- AC5: Given the whole change When `uv run --with pytest pytest` runs Then it exits 0  — check: command
## Edge cases
- The tests of this item do not call the returned tools and assert nothing about their results or their class, so item 03 can wrap them without changing a locked test.
- The warning is one line; no traceback goes to standard output.
- `load_knowledge_tools` asks the server once: one `MCPAdapter(url)`, one `list_tools()`, both inside the guard of `DISCOVERY_TIMEOUT_S`; no adapter context is kept open afterwards.
- The closed-port case uses the real adapter and may take up to `DISCOVERY_TIMEOUT_S`; it must end, not hang, and no client task may outlive the failed discovery.
- When the server lists neither `search` nor `list`, that is a failure: the warning is printed and `[]` returned.
- Live (person, not a criterion): a URL whose host is not loopback is refused by the server (ADR 0015) and gives the same warning.
## Out of scope
- The behaviour of a tool call, its text result and its error results (item 03).
- Passing the tools to the `Developer` (item 04) and reading the URL from the environment (item 05).
- Reconnecting or retrying discovery.
## Technical notes
Interfaces/contracts, in `src/tools/knowledge.py`:
```python
from langchain.mcp import MCPAdapter   # a module attribute: tests replace tools.knowledge.MCPAdapter
KNOWLEDGE_TOOL_NAMES = ("search", "list")
DISCOVERY_TIMEOUT_S = 10   # read when load_knowledge_tools runs, so a test can shorten it
async def load_knowledge_tools(url: str) -> list[BaseTool]
```
The module reaches the adapter only as `MCPAdapter(url)` then `await adapter.list_tools()`. The exception type in the warning is the class name of the exception. Stand-ins (written by the test author): a real `MCPServer` of `mcp.server.mcpserver` shaped like `knowledge/server.py`, handed to the real adapter (in-process or on a loopback port), with `tools.knowledge.MCPAdapter` replaced to return it; and a fake adapter whose `list_tools()` raises or never returns. Tests run coroutines with `asyncio.run` (no `pytest-asyncio`) and put `src/` on `sys.path` themselves; `tests/conftest.py` is not changed.
Files expected to change: `src/tools/knowledge.py` (new), `tests/test_knowledge_tools.py` (new)
Existing tests expected to change: none
Dependencies to add: none (the client comes from item 01)
Docs to update: none (item 06)
## Manual checks
none (no step needs the running stack)

<!-- sdlc:built-from {"slice":"d1e6df66fe0a"} -->
