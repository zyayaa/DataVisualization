---
id: 003
title: "The developer agent consults the knowledge MCP"
ui: none              # none | web | cli
architecture: change    # none | change
source_issue:         # optional inbox issue number
---
**Goal:** The developer agent can search the embedded PDFs through the knowledge MCP server while it plans and draws its charts, and the agent still runs when that server is down.

**Why now / problem:** Epic 002 made the PDFs (for example *Fundamentals of Data Visualization*) searchable over MCP and left connecting the agent to a later epic. Today the developer works only from its fixed system prompt, so nothing in the PDFs can shape the charts it makes.

**In scope:**
- The developer agent gets the knowledge server's `search` and `list` tools next to its three sandbox tools
- The developer's instructions tell it to consult the knowledge before it chooses and draws charts
- The agent reads the knowledge MCP URL and the LiteLLM proxy URL from environment variables instead of hard-coding them
- Startup behaviour when the server cannot be reached (a warning, then a run without the knowledge tools)
- The README and `docs/architecture.md` updated for what changes in running the agent

**Out of scope:**
- The Reviewer: it gets no knowledge tools, and its single structured-output review stays as it is
- Any change to the knowledge service, its tools, ingestion or database
- New MCP tools, authentication on the MCP server, or access from the LAN
- Letting the sandbox reach the knowledge server (it keeps no network)
- Making the request in `src/main.py` configurable, or any new CLI option
- Reconnecting to the MCP server when it goes away during a run

**Done when:** <!-- 3-6 checks, each observable -->
1. With the stack up and at least one PDF ingested, a run of `uv run python src/main.py` prints a knowledge `search` call by the developer and its result, with file name and page.
2. With `knowledge` stopped (`docker compose stop knowledge`), the agent prints one warning that names the MCP URL it tried and still runs through the developer and the reviewer to the end.
3. When a knowledge call fails during a run (for example Ollama stopped, so `search` returns an embedding-service error), the run does not crash: the developer receives the error as that tool's result and goes on.
4. The developer's final summary names the PDF file and page of each guideline it took from the knowledge.
5. The developer keeps its three sandbox tools, the Reviewer has no knowledge tools, and the review loop still ends on approval or after ten reviews.
6. With the MCP URL variable set to an address where no server listens, the agent's warning names that address, so the variable is the URL it actually uses.

**Constraints:**
- Python `>=3.15` in the root `uv` project's `.venv`. The run command stays `uv run python src/main.py` from the repository root
- The knowledge service (its own `uv` project in `knowledge/`) is not changed
- The agent reaches the server only from the host, at `http://127.0.0.1:8765/mcp` by default. The server has no authentication and refuses a non-loopback `Host` or `Origin`
- The sandbox stays without a network
- No new secret. The two URL variables are plain settings, not secrets, and `env.example` lists them
- The server is stateful: a session from before `docker compose restart` gets a 404 and does not carry over to a new run

**External facts:**
- Can `langchain-mcp-adapters` be installed alongside `mcp` 2.x?
  - Answer: No. 0.3.2 (2026-08-06), the latest, requires `mcp>=1.24.0,<2.0.0` ("cap mcp below 2.0.0 to prevent import failures"). The repository is archived: "Please migrate to `langchain[mcp]`".
  - Source: https://pypi.org/pypi/langchain-mcp-adapters/json and https://github.com/langchain-ai/langchain-mcp-adapters, read 2026-11-29
- Does `langchain[mcp]` work with `mcp` 2.x, Streamable HTTP and the project's pins on Python 3.15?
  - Answer: Yes, in beta ("requires `langchain[mcp]>=1.4.0` and is in beta"). An `http` URL is "reached over Streamable HTTP". `fastmcp-slim` 4.2.6 requires `mcp>=2.3.0,<3.0.0`. `uv pip compile` of `langchain[mcp]==1.5.2` with langchain-core 1.8.5, langgraph 1.2.24 and langchain-openai 1.8.5 for Python 3.15 resolves to `fastmcp` 4.2.6 and `mcp` 2.3.0.
  - Source: https://docs.langchain.com/oss/python/langchain/mcp/index.md and https://pypi.org/pypi/fastmcp-slim/4.2.6/json, read 2026-11-29; a local `uv pip compile` run, 2026-11-29
- Can MCP tools loaded as LangChain tools be called synchronously?
  - Answer: No. "`MCPAdapter` is an async context manager" (`await adapter.list_tools()`), and the adapter tools are built with a coroutine only. The graph has to run through `ainvoke`/`astream`.
  - Source: https://docs.langchain.com/oss/python/migrate/langchain-mcp-adapters.md, read 2026-11-29
- What reaches the model when an MCP tool returns an error?
  - Answer: "`isError=True` becomes a `ToolMessage(status="error")`; transport failures raise." A tool error goes back to the model as the result. A lost connection raises an exception.
  - Source: https://docs.langchain.com/oss/python/migrate/langchain-mcp-adapters.md, read 2026-11-29
- What does the model see from a tool that returns a list (`structuredContent` `{"result": [...]}`)?
  - Answer: The adapter keeps `structuredContent` as the artifact, which is not sent to the model, and passes the text content. An `mcp` 2.3.0 `MCPServer` tool returning `list[dict]` also sends each row as a JSON `TextContent`, so the model sees the rows.
  - Source: https://raw.githubusercontent.com/langchain-ai/langchain-mcp-adapters/main/langchain_mcp_adapters/tools.py, read 2026-11-29; a local call of `MCPServer.call_tool` with `mcp` 2.3.0, 2026-11-29
- With no outer `async with client:` held open, does each call of a `langchain[mcp]` tool open its own MCP session and close it when the call returns (`fastmcp` 4.2.6)?
  - Answer: Yes. Each tool call "opens the client, runs the MCP call, and releases it". The `Client` counts nested contexts: `_disconnect` "Only stops session when counter reaches 0", which stops the background session task and closes the transport. The next `_connect` finds no session task, starts a new one and negotiates again (`initialize` in legacy mode).
  - Source: https://docs.langchain.com/oss/python/langchain/mcp/connections.md, read 2026-11-29; `fastmcp/client/client.py` (`_connect`, `_disconnect`, `_stop_session`, `_session_runner`) in the `fastmcp-slim` 4.2.6 wheel from PyPI, read 2026-11-29

**Assumptions:**
- [x] A1: The developer gets both server tools, `search` and `list`, with the names and arguments the server already has.
- [x] A2: ~~The MCP URL is fixed in the code at `http://127.0.0.1:8765/mcp`, like the proxy URL, so there is no new environment variable.~~
- [x] A3: The server is checked once, at startup. If it disappears during the run, a failed call is reported to the developer as that tool's error and the run continues; nothing reconnects.
- [x] A4: The developer is told to cite the PDF file name and page of every guideline it used, which is what check 4 tests.
- [x] A5: Check 1 is tested with a stack test (`STACK_TESTS=1`, run by a person), and the startup and error handling get static tests that need no Docker.
- [x] A6: Both URL variables are optional. When one is unset, the agent uses today's value (`http://127.0.0.1:8765/mcp` and `http://localhost:4000/v1`), as the knowledge service does with `KNOWLEDGE_EMBEDDINGS_URL`. The design picks the variable names.
