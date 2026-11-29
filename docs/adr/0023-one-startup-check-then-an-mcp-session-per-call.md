---
id: 0023
title: One startup check, then an MCP session per call
status: proposed
epic: 003
supersedes:
---
## Context
The server is checked once, at startup; if it is down the agent prints one warning that names the URL it tried and runs without the knowledge tools (A3, checks 2 and 6 of the brief). Reconnecting during a run is out of scope. The brief's constraint says the server is stateful: a session from before a restart gets a 404.

The `langchain` 1.5.2 installed in `.venv` documents how its tools connect (`langchain/mcp/adapter.py`, `langchain/mcp/tools.py`): `list_tools()` opens the connection by itself; "Each holds the adapter's client, so the tools stay callable after this adapter's context exits"; and every call of a tool runs inside its own `async with client:`.

The URL now comes from a variable (ADR 0025), so whatever answers at that URL decides which tools it advertises.
## Decision
- `load_knowledge_tools(url)` in `src/tools/knowledge.py` builds `MCPAdapter(url)` and awaits `list_tools()` once, within 10 seconds. This discovery is the startup check; there is no separate probe.
- It keeps only the tools named `search` and `list`.
- On any failure (a string that is not an `http` URL, a refused connection, a refused `Host`, no answer in time, neither tool listed) it prints one line, `[WARNING] Knowledge MCP server not reachable at <url> (<exception type>); running without the knowledge tools.`, and returns no tools. The Developer is then built with its three sandbox tools and without the knowledge instructions.
- No adapter context is held open during the run. Each knowledge call opens its own connection. Nothing is retried, and nothing is kept between runs.
## Alternative rejected
- Hold `async with MCPAdapter(url)` open around the whole run, so one session serves every call. It saves a handshake per call. It lost because the whole run would sit inside the client's context: a server restart would leave a dead session id that fails every later call (the brief's constraint), closing the session could fail after a run that succeeded, and `src/main.py` would have to wrap the graph in it.
- Give the developer every tool the server lists. It lost because the developer's tool set would be decided by whatever answers at a configurable URL, not by this repository (A1 names two tools).
## Consequences
- Each call pays one handshake on loopback.
- A server that comes back during a run answers the next call. No code is written for that, and it is not promised: a server that is down at startup stays unused for the whole run (A3).
- A URL whose host is not loopback is refused by the server (ADR 0015) and gives the same warning.
- A tool added to the server later is not offered to the developer until its name is added here.
