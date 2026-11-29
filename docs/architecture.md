# Architecture

This document describes the repository as it is on `main` after pull request #14. Anything labelled **Intent** is stated or implied by the project but has no code behind it.

## Purpose

- **Intent** (from `pyproject.toml`): "LangChain and LangGraph project for data visualization". The project name is `data-visualization-agent`.
- **Implemented:** a LangGraph agent that explores the parquet data in `workspace/`, writes and runs Python in the `sandbox` container to draw Seaborn charts, and has a second LLM review the resulting PNGs until they pass or `REVIEWER_MAX_ROUNDS` reviews have run (default three). The request it works on is fixed in `src/main.py`. Before it chooses and draws the charts, the developer can search the embedded PDFs through the knowledge MCP server. When that server cannot be reached at startup, the run goes on without it.

## Components

| Component | Path | State |
|---|---|---|
| Entry point and graph | `src/main.py` | Implemented |
| Agents | `src/agents/` (`agentstate.py`, `developer.py`, `reviewer.py`) | Implemented |
| Tools | `src/tools/` (`filesystem.py`, `shell.py`, `sandbox.py`, `knowledge.py`) | Implemented |
| Data workspace | `workspace/` | One dataset; read and written by the agent through the sandbox |
| Project metadata | `pyproject.toml`, `uv.lock` | Implemented |
| Compose stack | `compose.yaml` | Implemented: services `sandbox`, `litellm`, `db`, `vectordb`, `knowledge` |
| Sandbox image | `sandbox/Dockerfile` | Implemented |
| LiteLLM proxy config | `litellm/config.yaml` | Implemented: aliases `haiku` and `nomic-embed-text` |
| Knowledge service | `knowledge/` | Compose service `knowledge`: polls `knowledge/pdfs/`, embeds PDFs into `vectordb`, serves MCP on `127.0.0.1:8765` |
| Watched PDF folder | `knowledge/pdfs/` | Bind-mounted read-only; PDFs are git-ignored |
| Example env file | `env.example` | Implemented (names and placeholders, no secrets) |
| Tests | `tests/`, `tests/stack/` | Implemented |
| Workflow tooling | `.sdlc.json`, `.claude/settings.json`, `.github/ISSUE_TEMPLATE/sdlc-inbox.yml`, `docs/epics/` | Development process only, not part of the runtime |

### `src/main.py`

- Calls `load_dotenv()` at import time and reads `LITELLM_MASTER_KEY`; it raises `ValueError` if the variable is unset.
- Builds one `ChatOpenAI` client for the model `haiku` at the URL in `LITELLM_BASE_URL` (default `http://localhost:4000/v1`), with the master key as the API key and `max_retries=2`. Both agents share it.
- Loads the knowledge tools once, before the graph is built, from the URL in `KNOWLEDGE_MCP_URL` (default `http://127.0.0.1:8765/mcp`). When they cannot be loaded it prints one warning that names the URL and goes on without them (ADR 0023).
- Builds a `StateGraph(AgentState)` with three nodes: `developer`, `developer_tools` (a `ToolNode` over the developer's tools) and `reviewer`. Edges: `START → developer`; `developer → developer_tools` while the last message has tool calls, otherwise `developer → reviewer`; `developer_tools → developer`; `reviewer → __end__` when approved or after `REVIEWER_MAX_ROUNDS` reviews (default three), otherwise `reviewer → developer`.
- Runs the graph once on a fixed request (explore the parquet files, focus on "Vila Nova de Famalicao", produce two Seaborn charts) with `recursion_limit=500`, through `asyncio.run` and `graph.astream` (ADR 0022), and prints every message each step adds. The limit leaves room for five review rounds of up to about 40 tool calls each. The nodes and the sandbox tools are synchronous; LangGraph runs them in threads.
- Imports its modules as top-level packages (`agents`, `tools`), so it is run from the repository root as `uv run python src/main.py`.

### `src/agents/`

- `AgentState` extends LangGraph's `MessagesState` with `approved: bool` and `attempts: int`.
- `Developer` binds its tools to the model: the three sandbox tools and, when they were loaded, the knowledge tools `search` and `list`. It prepends a fixed system prompt: explore each parquet file with pandas first, then write `generate_charts.py` following Seaborn rules (theme, chart choice, colour-blind palettes, titles and units), save PNGs at 300 dpi in `/workspace` and check they exist. With the knowledge tools, the prompt also tells it to consult the PDFs before it chooses and draws the charts, to treat what it finds as reference text, and to name the PDF file and page of each guideline in its final summary.
- `Reviewer` uses the model with structured output (`VisualReview`: `approved`, `detected_issues`, `fix_instructions`). It reads every `./workspace/*.png` on the host, relative to the current directory, and sends them base64-encoded to the model. On rejection it adds a message with the issues and fix instructions for the developer; on no PNGs it adds a message saying so. It stops after `REVIEWER_MAX_ROUNDS` reviews (default three). It has no tools.

### `src/tools/`

- `sandbox.py`: a module-level `docker.from_env()` client; `sandbox()` returns the container that carries the Compose labels of project `data-visualization-agent` and service `sandbox`, and raises a clear error when none is running (ADR 0019).
- `filesystem.py`: `list_workspace_files` runs `ls -la /workspace` in the sandbox; `save_python_script` writes a `.py` file into `/workspace` with `put_archive`, keeping only the last path segment of the name.
- `shell.py`: `execute_command` runs `timeout 30s bash -c <command>` in the sandbox in `/workspace`, as `root`, and returns the exit code, stdout and stderr.
- `knowledge.py`: `load_knowledge_tools(url)` asks the MCP server for its tools once, through `langchain.mcp.MCPAdapter` (ADR 0020), and keeps `search` and `list`. Each call opens its own MCP session (ADR 0023). The tools return plain text, and every failure of a call comes back as an error result instead of an exception (ADR 0024).

### `workspace/`

- `workspace/dataset.parquet`, stored with Git LFS (`.gitattributes` tracks `*.parquet`). By its original file name it holds hourly electric-mobility (EV charging) consumption. Its schema is not documented in the repository; the agent discovers it at run time.
- The agent writes scripts and PNG charts into this folder through the sandbox mount.

### Compose stack

`docker compose up -d` from the repository root starts five containers under the fixed project name `data-visualization-agent`.

- `litellm`: the LiteLLM proxy, pinned to `ghcr.io/berriai/litellm:v1.108.18`. It listens on `127.0.0.1:4000` only, serving an OpenAI-compatible API, the admin UI at `/ui` and an unauthenticated readiness check at `/health/readiness`. It serves one alias, `haiku`, mapped to `anthropic/claude-haiku-5-5` and authenticated with `ANTHROPIC_API_KEY` (ADR 0017).
- `db`: Postgres (`postgres:16`) for LiteLLM's own records, with no published port. Its data is in the named volume `litellm_pgdata`. `litellm` starts only once `db` reports healthy (ADR 0004).
- `sandbox`: built from `sandbox/Dockerfile` (`python:3.15-slim`, pandas, seaborn, matplotlib, scipy, pyarrow, tabulate, non-root `sandboxuser`, `MPLBACKEND=Agg`). It idles on `tail -f /dev/null`, with Docker's init process as PID 1. It has no network (`network_mode: none`), no secrets and one mount: `workspace/` at `/workspace`, read-write (ADR 0001). It has no fixed container name; it is found by its Compose labels (ADR 0019). Its main process runs as `sandboxuser` (ADR 0006); the agent's commands are exec'd as `root`.
- `vectordb`: Postgres with pgvector (`pgvector/pgvector:0.8.7-pg16`) for the PDF chunks, with no published port. Its data is in the named volume `knowledge_pgdata`, separate from `litellm_pgdata` (ADR 0008).
- `knowledge`: built from `knowledge/Dockerfile` (Python 3.15-slim, its own `uv` project in `knowledge/`, ADR 0014). It runs as one process (ADR 0009).
  - **Ingestion thread:** it polls `/pdfs`, the read-only bind mount of `knowledge/pdfs/`, every five seconds and reconciles it with the database.
    - A file is read only once two scans agree on its size and time. Its SHA-256 is cached in memory, so an unchanged file is hashed once per start.
    - New or changed PDFs are extracted with pypdf and cut into page-bound chunks of at most 1,500 characters (`knowledge/core.py`). Each chunk is embedded through the proxy, logging `embedding <file>: chunk i/n`, and the document is written in one transaction.
    - Deleted PDFs lose their rows and chunks. PDFs with no text, or that cannot be read, are skipped and any earlier version of them is removed. The skip is remembered in memory, once per name and hash, so it is logged once more after a restart.
    - Failures are logged and retried at the next scan (ADR 0010, 0012, 0016).
  - **MCP server:** the main thread serves MCP over Streamable HTTP at `http://127.0.0.1:8765/mcp`, with no authentication. It has two tools: `search` (query, limit 1–20; bad arguments and an embedding outage are tool errors) and `list`.
  - **Host and Origin checks:** it refuses requests whose `Host` header is not `127.0.0.1`, `localhost` or `[::1]`. When an `Origin` is sent, it must be `http://` on one of those hosts (ADR 0015).
  - **Startup:** it starts once `vectordb` is healthy and creates its schema itself (ADR 0013).
  - **Embeddings URL:** it calls the proxy at the URL in `KNOWLEDGE_EMBEDDINGS_URL`, which `compose.yaml` sets to `http://litellm:4000/v1/embeddings`, also the default in the code.
- The proxy serves the embedding alias `nomic-embed-text`, routed to the user's Ollama at `http://host.docker.internal:11435` (ADR 0011). Ollama runs on the host, outside the stack; the stack never pulls the model.

The agent (`src/main.py`) is not a container. It runs on the host.

## Boundaries

- The host calls the proxy at `http://127.0.0.1:4000` with the master key. The proxy is not reachable from the LAN.
- The host caller never sends an Anthropic credential. Only `litellm` holds `ANTHROPIC_API_KEY` and talks to Anthropic. The proxy forwards no client headers.
- The host controls `sandbox` through the Docker Engine API (`exec`, `put_archive`), finding it by the Compose labels `com.docker.compose.project=data-visualization-agent` and `com.docker.compose.service=sandbox`.
- `sandbox` may call nothing: not the internet, not the proxy, not the database, not the host. Data enters and leaves it only through `workspace/`.
- Only `litellm` talks to Anthropic, to `db` and to the user's Ollama on the host (`host.docker.internal:11435`).
- `knowledge` calls `litellm` at `http://litellm:4000` with the master key, for embeddings only. It is the only client of `vectordb`.
- The agent on the host calls the MCP server at the URL in `KNOWLEDGE_MCP_URL`, by default `http://127.0.0.1:8765/mcp`, for the developer's `search` and `list` tools only. The reviewer does not call it. The server is not reachable from the LAN and has no authentication.
  - It accepts only a loopback `Host` header and, when an `Origin` is sent, only a loopback `Origin`.
  - So it refuses DNS-rebinding pages, pages from other sites and other containers on the Compose network, which reach it as `knowledge:8765`.
  - `sandbox` has no network, so it cannot connect at all.
- `sandbox` cannot reach `vectordb` or `knowledge`.
- The chart PNGs in `workspace/` are sent to Anthropic, through the proxy, by the reviewer.
- The text of the PDF chunks that `search` returns, and the file names that `list` returns, are sent to Anthropic, through the proxy, as part of the developer's conversation.
- No container mounts the repository root, `.env` or the Docker socket.

## Data model

- `AgentState`: the LangGraph message list plus `approved` and `attempts`. It lives in memory for one run; nothing is persisted.
- Files in `workspace/`: the dataset, and the scripts and PNGs the agent writes. They stay after a run.
- The stack's Postgres database belongs to LiteLLM, which creates and migrates its schema; no code in this repository reads or writes it.
- `vectordb` holds the database `knowledge`, owned by the knowledge service. The service creates it with idempotent statements at every start.
  - `documents`: one row per embedded PDF, with `file_name` (unique), `sha256`, `pages` and `embedded_at`.
  - `chunks`: `document_id` (deleted with its document), a 1-based `page`, an `ordinal` that is the position within the document, the `text` without its prefix, and `embedding vector(768)` under an HNSW cosine index.
  - The vector size is fixed by `nomic-embed-text` (768). Changing the model means a new decision and re-embedding.

## Dependencies

Runtime: Python, managed with `uv` (`uv sync` to set up). `pyproject.toml` declares `requires-python = ">=3.15"` (ADR 0021); the project's `.venv` and the sandbox image use Python 3.15.

| Declared dependency | Used by |
|---|---|
| `langgraph` | `src/main.py` (graph), `src/agents/agentstate.py` |
| `langchain-core` | agents and tools (messages, `@tool`, model interface) |
| `langchain-openai` | `src/main.py` (`ChatOpenAI` against the proxy) |
| `langchain[mcp]` | `src/tools/knowledge.py` (`langchain.mcp.MCPAdapter`); the extra brings `fastmcp` and `mcp` 2.x |
| `pydantic` | `src/main.py` (`SecretStr`), `src/agents/reviewer.py` (`VisualReview`) |
| `python-dotenv` | `src/main.py` (`load_dotenv()`) |
| `docker` | `src/tools/sandbox.py` |

Locked versions are in `uv.lock`. Development: `types-docker`. `pytest` is not declared; it is supplied with `uv run --with pytest`.

The stack needs Docker Engine with Compose v2 and the images set in `compose.yaml`.

The stack also needs:
- the pgvector image (`pgvector/pgvector:0.8.7-pg16`);
- the user's Ollama on port 11435, with `nomic-embed-text` pulled;
- Docker Desktop on macOS, for `host.docker.internal`. On Linux it needs a `host-gateway` mapping, which is not set up.

The knowledge service's Python dependencies (`mcp`, `pypdf`, `psycopg`) are declared in `knowledge/pyproject.toml` and locked in `knowledge/uv.lock`, not in the root project. The root lock carries its own `mcp`, brought by `langchain[mcp]`; the root `pyproject.toml` does not name it.

## Configuration and secrets

- `.env` at the repository root is read by Docker Compose (variable substitution) and by `load_dotenv()` in `src/main.py`. It is git-ignored (ADR 0005).
- `env.example` lists the names: `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `UI_USERNAME`, `UI_PASSWORD`, `POSTGRES_PASSWORD`, `ANTHROPIC_API_KEY`, `KNOWLEDGE_DB_PASSWORD`. It is not named `.env.example` because the project's permission rules deny reading `.env.*`.
- Each container receives only the variables `compose.yaml` gives it by name; Compose refuses to start if any is unset. `sandbox` receives none.
- `knowledge` receives `LITELLM_MASTER_KEY` and `KNOWLEDGE_DB_PASSWORD`, plus the plain setting `KNOWLEDGE_EMBEDDINGS_URL`, which is not a secret and not in `.env`. `vectordb` receives `KNOWLEDGE_DB_PASSWORD`.
- `LITELLM_SALT_KEY` is set once. LiteLLM cannot rotate it in place.
- The host code reads `LITELLM_MASTER_KEY` and two optional plain settings, `LITELLM_BASE_URL` and `KNOWLEDGE_MCP_URL`. `env.example` lists the two as commented lines with their defaults (ADR 0025). No container receives them.

## Tests and checks

- Static tests in `tests/` read the repository files (`compose.yaml`, `litellm/config.yaml`, `env.example`, the README) and never touch Docker or `.env`. The configured check is `uv run --with pytest pytest`.
- The stack suite in `tests/stack/` is skipped unless `STACK_TESTS=1`; a person runs it with Docker and `.env`.
- Static tests cover, without Docker, the startup and error handling of `src/tools/knowledge.py`, the `Developer`'s tools and prompt, and child runs of `src/main.py` against a stand-in chat endpoint, including runs that reach the review cap. A stack test runs the agent against the live stack. The `Reviewer` has no tests of its own.
- No lint or type-check configuration is present in `pyproject.toml`.

## Decision records

In `docs/adr/`:

- 0001: The sandbox has no network and is controlled through Docker exec
- 0002: Fixed Compose project name; the sandbox is found by labels (superseded by 0018)
- 0003: The proxy holds the Claude subscription token, behind a gate that can stop the epic (superseded by 0017)
- 0004: LiteLLM gets a Postgres database as a third service
- 0005: One root .env, an example named env.example, secrets mapped by name
- 0006: The sandbox runs as the image's user, with no user remapping
- 0007: The capability gate is a live probe with a direct control request, run before the build (superseded by 0017)
- 0008: PDF vectors in a separate pgvector service
- 0009: One knowledge service runs ingestion and MCP
- 0010: Poll the folder and reconcile with the database
- 0011: Embed via a LiteLLM alias with the master key
- 0012: Page-bound chunks of at most 1,500 characters
- 0013: Store 768-dimension vectors under an HNSW index
- 0014: knowledge is its own uv project and image
- 0015: Serve MCP on host loopback with a Host check
- 0016: Extract PDF text with pypdf
- 0017: The proxy calls Anthropic with a pay-as-you-go API key
- 0018: The sandbox has the fixed container name sandbox (superseded by 0019)
- 0019: The sandbox is found by its Compose labels again
- 0020: Use langchain[mcp] as the MCP client
- 0021: The root project requires Python 3.15
- 0022: Run the graph with astream; nodes stay synchronous
- 0023: One startup check, then an MCP session per call
- 0024: Knowledge tools return text and never raise
- 0025: Two optional URL settings, commented in env.example
