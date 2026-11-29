---
id: 0020
title: Use langchain[mcp] as the MCP client
status: proposed
epic: 003
supersedes:
---
## Context
The developer needs the knowledge server's `search` and `list` as LangChain tools, with the names and arguments the server already has (A1). The root project declares `langchain` but imports nothing from it.

- The brief's External fact "Can `langchain-mcp-adapters` be installed alongside `mcp` 2.x?" says no: it caps `mcp` below 2.0.0 and its repository is archived in favour of `langchain[mcp]`.
- The brief's External fact "Does `langchain[mcp]` work with `mcp` 2.x, Streamable HTTP and the project's pins on Python 3.15?" says yes, in beta, and that `langchain[mcp]==1.5.2` resolves with the project's pins to `fastmcp` 4.2.6 and `mcp` 2.3.0.
- The `langchain` 1.5.2 already installed in the project's `.venv` contains `langchain/mcp/adapter.py`: `MCPAdapter(target)` accepts an `http`/`https` URL string and `await adapter.list_tools()` returns LangChain tools. Only the `fastmcp` package that the `mcp` extra brings is missing.
- The static test `test_ac1_edge_lock_is_generated_for_this_project_and_root_untouched` in `tests/test_knowledge_service_files.py` forbids the root `pyproject.toml` from naming `mcp`, `psycopg` or `pypdf`.
## Decision
- In the root `pyproject.toml` the dependency `langchain` becomes `langchain[mcp]>=1.5.2`, and `uv.lock` is locked again. `mcp` and `fastmcp` arrive through the extra; the root `pyproject.toml` names neither.
- Only `src/tools/knowledge.py` imports `langchain.mcp`.
## Alternative rejected
- Two hand-written `@tool` functions over a standard-library JSON-RPC client, like `McpSession` in `tests/stack/conftest.py`. It adds no dependency and stays synchronous. It lost because the agent's code would then own the MCP handshake, the session header, the protocol version and the event-stream parsing, and because the tools' names, arguments and descriptions would be copied by hand instead of read from the server (A1).
- `langchain-mcp-adapters`: it cannot be installed next to `mcp` 2.x (External fact above).
## Consequences
- The MCP support of `langchain` is in beta, so its API may change on an upgrade. `uv.lock` pins the version, and one module imports it.
- The root environment gains `fastmcp`, `mcp` and what they depend on.
- The root lock and `knowledge/uv.lock` each carry their own `mcp` (2.3.0 in both today). They may drift apart; client and server only meet over the wire. ADR 0014 stands: the service's code is still checked by the stack suite, not by the root check.
- The adapted tools are asynchronous only, which forces ADR 0022.
