# data-visualization-agent

LangChain/LangGraph project for data visualization (early scaffold). Python, managed with `uv`.

## Commands

- Setup: `uv sync`
- Test: `uv run --with pytest pytest`. Static tests live in `tests/`. The stack suite in `tests/stack/` is skipped unless `STACK_TESTS=1` and only a person runs it (it needs Docker and `.env`). The exit-5 tolerance in `.sdlc.json` no longer has an effect; only the user can remove it, on the base branch.
- Run: `uv run python src/main.py` (optional env: `KNOWLEDGE_MCP_URL`, default `http://127.0.0.1:8765/mcp`; `LITELLM_BASE_URL`, default `http://localhost:4000/v1`; `REVIEWER_MAX_ROUNDS`, default 3)
- Stack: copy `env.example` to `.env` and fill it in, then `docker compose up -d` (litellm, db, sandbox, vectordb, knowledge, lens, clickhouse); `docker compose down` stops it (`down -v` deletes the `litellm_pgdata`, `knowledge_pgdata` and `lens_clickhouse_data` volumes, so all stored traces too).
- Stack tests (person only): `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v`

## Traps

- `pyproject.toml` requires Python `>=3.15`; use the `.venv` that `uv` creates.
- `workspace/` holds the data. `*.parquet` is stored with Git LFS (see `.gitattributes`), so `git-lfs` must be installed before cloning; without it the file is a small text pointer. Add other large formats to `.gitattributes` before committing them.
- PDFs in `knowledge/pdfs/` are git-ignored. The service in `knowledge/` is its own `uv` project (not the root one); Ollama with `nomic-embed-text` must run on the host at port 11435.
- The knowledge service uses MCP SDK 2.x (`mcp.server.mcpserver.MCPServer`). Raise `ToolError` (from `mcp.server.mcpserver.exceptions`) for errors the client should see; any other exception reaches the client only as "Error executing tool <name>".
- An MCP tool returning `list[...]` is wrapped as `{"result": [...]}` in `structuredContent`; clients and stack tests must unwrap it.
- The MCP server is stateful: after `docker compose restart` a client must open a new session (the old `Mcp-Session-Id` gets 404).
- `docker compose up -d` does not restart `litellm` when only `litellm/config.yaml` changes; run `docker compose restart litellm` after editing it.
- Secrets come from `.env` via `python-dotenv`; never commit it.
- The example file is `env.example` (not `.env.example`) because agents cannot read `.env.*`. `.env` and `.env.*` are git-ignored by the committed `.gitignore`.
- The knowledge tools are asynchronous, so the graph runs through `astream`, not `stream`.
- A static test that imports `agents.developer` must replace `docker.from_env` first.
- `tests/stack/test_agent_knowledge.py` is a full paid agent run (real model, tokens); a person runs it.
