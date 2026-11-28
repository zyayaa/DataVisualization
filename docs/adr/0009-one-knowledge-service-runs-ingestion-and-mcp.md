---
id: 0009
title: One knowledge service runs ingestion and MCP
status: accepted
epic: 002
supersedes:
---
## Context
The brief asks for "a new Compose service" whose code lives in `knowledge/`, which watches a folder and embeds PDFs, and for an MCP server with `search` and `list`. Both parts read the same tables and the `search` tool calls the same embedding endpoint as ingestion. Done-when 5 requires the service to keep running while Ollama is stopped.
## Decision
One service, `knowledge`, runs one Python process. `server.py` creates the schema, starts the polling loop (ADR 0010) in a daemon thread, and then runs the MCP server in the main thread. The loop catches and logs every error per document and per scan, so an Ollama, proxy or database failure never ends the thread or the process. The MCP tools open their own short database connection per call.
## Alternative rejected
Two services from the same image, `knowledge-ingest` and `knowledge-mcp`. Each could be restarted on its own, and a crash in one would not stop the other. It lost because the brief names one service, it doubles the Compose entries, health and start-up order to maintain, and the isolation it buys is already given by catching errors in the loop; a single user does not need independent scaling.
## Consequences
- One container, one image, one log stream (`docker compose logs knowledge`).
- An uncaught crash stops both ingestion and search. The loop's error handling is what Done-when 5 rests on, so it needs a test.
- Tools run blocking calls (database, embedding). That is acceptable for one local user; concurrent heavy use would need async calls or a worker pool.
