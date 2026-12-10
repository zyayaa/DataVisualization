# data-visualization-agent

LangChain/LangGraph project for data visualization (early scaffold). A Docker Compose stack runs five services: `litellm` (an LLM proxy), `db` (its Postgres database), `sandbox` (a container for code an LLM generates), `vectordb` (a Postgres with pgvector for PDF chunks) and `knowledge` (embeds PDFs and serves them over MCP), plus `lens` and its `clickhouse` (agent traces, opened from the LiteLLM dashboard sidebar).

## Set-up

1. Copy the example file: `cp env.example .env`
2. Fill in `.env`: every name in it needs a value. Use letters, digits, `-` and `_` only; `LITELLM_MASTER_KEY` must start with `sk-`.
3. Start the stack: `docker compose up -d`. The first run builds the sandbox image and can take minutes.

The proxy listens on `http://127.0.0.1:4000` (loopback only). The admin UI is at `http://127.0.0.1:4000/ui`; log in with `UI_USERNAME` and `UI_PASSWORD`. API callers send `Authorization: Bearer <LITELLM_MASTER_KEY>`.

`docker compose down` stops the stack. Two checkouts of the repository on one host share one stack, because the project name is fixed. The sandbox has no fixed container name, so it cannot collide with another project's container (`docs/adr/0019-the-sandbox-is-found-by-its-compose-labels-again.md`).

## Running the agent

Start the stack with `docker compose up -d`, then run the agent from the repository root: `uv run python src/main.py`.

Three variables are optional; the agent reads them from the environment on the host and falls back to a default:

- `KNOWLEDGE_MCP_URL`, default `http://127.0.0.1:8765/mcp`: the knowledge server the agent loads its `search` and `list` tools from.
- `LITELLM_BASE_URL`, default `http://localhost:4000/v1`: the proxy the agent sends model calls to.
- `REVIEWER_MAX_ROUNDS`, default `3`: the most visual reviews the Reviewer runs before it stops. It must be a positive integer, or the agent refuses to start.

`KNOWLEDGE_MCP_URL` is read by the agent on the host. `KNOWLEDGE_EMBEDDINGS_URL` is a different setting, read in the `knowledge` container.

The knowledge server is checked once, at startup. When it cannot be reached, the agent prints a warning that names the URL and runs without the knowledge tools. If a knowledge call fails later, during the run, the error is reported to the developer; the agent does not reconnect.

The text of the PDF chunks that `search` finds, and the file names that `list` returns, are sent to Anthropic through the proxy, like the rest of the conversation.

## The salt key

`LITELLM_SALT_KEY` is generated once and never changed. It cannot be rotated in place: LiteLLM encrypts stored credentials with it, so a changed key makes them unreadable.

## The database volume

The volume `litellm_pgdata` holds the Postgres database of the proxy (keys, settings). `docker compose down` keeps it; `docker compose down -v` deletes it.

## The sandbox

The sandbox has no network, no secrets and one read-write mount: `workspace/` at `/workspace`. It runs as the image's own user, `sandboxuser`, with no user remapping (`docs/adr/0006-the-sandbox-runs-as-the-images-user-with-no-user-remapping.md`). On Linux, writes to the workspace mount may fail when the owner of `workspace/` has another user id than `sandboxuser`; this is a known limitation, not fixed with `user:`. The host reaches the sandbox only through `docker exec`, finding it by its Compose labels (project `data-visualization-agent`, service `sandbox`); use `docker compose exec sandbox …` by hand (`docs/adr/0001-the-sandbox-has-no-network-and-is-controlled-through-docker-exec.md`, `docs/adr/0019-the-sandbox-is-found-by-its-compose-labels-again.md`).

`workspace/*.parquet` is stored with Git LFS; without `git-lfs` the file is a small pointer.

## Claude models

The proxy serves one alias, `haiku`, mapped in `litellm/config.yaml` to `anthropic/claude-haiku-5-5`. It calls Anthropic with `ANTHROPIC_API_KEY` from `.env`, a pay-as-you-go key from console.anthropic.com; a Claude subscription does not work here.

## The PDF knowledge service

The embedding model must already be pulled on your Ollama at port 11435: run `ollama pull nomic-embed-text` first. The stack never pulls it.

1. Drop PDFs into `knowledge/pdfs/` (git-ignored). The `knowledge` service embeds new and changed files and forgets deleted ones.
2. Connect an MCP client on this machine to `http://127.0.0.1:8765/mcp`. The tools are `search` (a phrase, optional `limit` 1 to 20; returns file name, page, text and distance, closest first) and `list`.
3. Watch it work with `docker compose logs knowledge`.

## The knowledge database

`KNOWLEDGE_DB_PASSWORD` in `.env` is the password of `vectordb`. The volume `knowledge_pgdata` holds the PDF chunks and their embeddings; `docker compose down` keeps it and `docker compose down -v` deletes it (together with `litellm_pgdata`).

## Knowledge service limits

The MCP server has no authentication, so it is published on loopback only and is reachable from this machine only. PDFs without a text layer are skipped: there is no OCR. The stack is set up for Docker Desktop on macOS.

## Tests

- Static tests: `uv run --with pytest pytest`
- Stack tests (need Docker and `.env`; a person runs them): `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v`
