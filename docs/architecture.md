# Architecture

This document describes the repository as it is on `main` after pull request #14. Anything labelled **Intent** is stated or implied by the project but has no code behind it.

## Purpose

- **Intent** (from `pyproject.toml`): "LangChain and LangGraph project for data visualization". The project name is `data-visualization-agent`.
- **Implemented:** a LangGraph agent that explores the parquet data in `workspace/`, writes and runs Python in the `sandbox` container to draw Seaborn charts, and has a second LLM review the resulting PNGs until they pass or ten reviews have run. The request it works on is fixed in `src/main.py`.

## Components

| Component | Path | State |
|---|---|---|
| Entry point and graph | `src/main.py` | Implemented |
| Agents | `src/agents/` (`agentstate.py`, `developer.py`, `reviewer.py`) | Implemented |
| Tools | `src/tools/` (`filesystem.py`, `shell.py`, `sandbox.py`) | Implemented |
| Data workspace | `workspace/` | One dataset; read and written by the agent through the sandbox |
| Project metadata | `pyproject.toml`, `uv.lock` | Implemented |
| Compose stack | `compose.yaml` | Implemented: services `litellm`, `db`, `sandbox` |
| Sandbox image | `sandbox/Dockerfile` | Implemented |
| LiteLLM proxy config | `litellm/config.yaml` | Implemented: one alias, `haiku` |
| Example env file | `env.example` | Implemented (names and placeholders, no secrets) |
| Tests | `tests/`, `tests/stack/` | Implemented |
| Workflow tooling | `.sdlc.json`, `.claude/settings.json`, `.github/ISSUE_TEMPLATE/sdlc-inbox.yml`, `docs/epics/` | Development process only, not part of the runtime |

### `src/main.py`

- Calls `load_dotenv()` at import time and reads `LITELLM_MASTER_KEY`; it raises `ValueError` if the variable is unset.
- Builds one `ChatOpenAI` client for the model `haiku` at `http://localhost:4000/v1`, with the master key as the API key and `max_retries=2`. Both agents share it.
- Builds a `StateGraph(AgentState)` with three nodes: `developer`, `developer_tools` (a `ToolNode` over the developer's tools) and `reviewer`. Edges: `START → developer`; `developer → developer_tools` while the last message has tool calls, otherwise `developer → reviewer`; `developer_tools → developer`; `reviewer → __end__` when approved or after ten reviews, otherwise `reviewer → developer`.
- Runs the graph once on a fixed request (explore the parquet files, focus on "Vila Nova de Famalicao", produce two Seaborn charts) with `recursion_limit=100`, and prints each message.
- Imports its modules as top-level packages (`agents`, `tools`), so it is run from the repository root as `uv run python src/main.py`.

### `src/agents/`

- `AgentState` extends LangGraph's `MessagesState` with `approved: bool` and `attempts: int`.
- `Developer` binds the three tools to the model and prepends a fixed system prompt: explore each parquet file with pandas first, then write `generate_charts.py` following Seaborn rules (theme, chart choice, colour-blind palettes, titles and units), save PNGs at 300 dpi in `/workspace` and check they exist.
- `Reviewer` uses the model with structured output (`VisualReview`: `approved`, `detected_issues`, `fix_instructions`). It reads every `./workspace/*.png` on the host, relative to the current directory, and sends them base64-encoded to the model. On rejection it adds a message with the issues and fix instructions for the developer; on no PNGs it adds a message saying so. It stops after ten reviews.

### `src/tools/`

- `sandbox.py`: a module-level `docker.from_env()` client; `sandbox()` returns the container that carries the Compose labels of project `data-visualization-agent` and service `sandbox`, and raises a clear error when none is running (ADR 0019).
- `filesystem.py`: `list_workspace_files` runs `ls -la /workspace` in the sandbox; `save_python_script` writes a `.py` file into `/workspace` with `put_archive`, keeping only the last path segment of the name.
- `shell.py`: `execute_command` runs `timeout 30s bash -c <command>` in the sandbox in `/workspace`, as `root`, and returns the exit code, stdout and stderr.

### `workspace/`

- `workspace/dataset.parquet`, stored with Git LFS (`.gitattributes` tracks `*.parquet`). By its original file name it holds hourly electric-mobility (EV charging) consumption. Its schema is not documented in the repository; the agent discovers it at run time.
- The agent writes scripts and PNG charts into this folder through the sandbox mount.

### Compose stack

`docker compose up -d` from the repository root starts three containers under the fixed project name `data-visualization-agent`.

- `litellm`: the LiteLLM proxy, pinned to `ghcr.io/berriai/litellm:v1.108.18`. It listens on `127.0.0.1:4000` only, serving an OpenAI-compatible API, the admin UI at `/ui` and an unauthenticated readiness check at `/health/readiness`. It serves one alias, `haiku`, mapped to `anthropic/claude-haiku-5-5` and authenticated with `ANTHROPIC_API_KEY` (ADR 0017).
- `db`: Postgres (`postgres:16`) for LiteLLM's own records, with no published port. Its data is in the named volume `litellm_pgdata`. `litellm` starts only once `db` reports healthy (ADR 0004).
- `sandbox`: built from `sandbox/Dockerfile` (`python:3.15-slim`, pandas, seaborn, matplotlib, scipy, pyarrow, tabulate, non-root `sandboxuser`, `MPLBACKEND=Agg`). It idles on `tail -f /dev/null`, with Docker's init process as PID 1. It has no network (`network_mode: none`), no secrets and one mount: `workspace/` at `/workspace`, read-write (ADR 0001). It has no fixed container name; it is found by its Compose labels (ADR 0019). Its main process runs as `sandboxuser` (ADR 0006); the agent's commands are exec'd as `root`.

The agent (`src/main.py`) is not a container. It runs on the host.

## Boundaries

- The host calls the proxy at `http://127.0.0.1:4000` with the master key. The proxy is not reachable from the LAN.
- The host caller never sends an Anthropic credential. Only `litellm` holds `ANTHROPIC_API_KEY` and talks to Anthropic. The proxy forwards no client headers.
- The host controls `sandbox` through the Docker Engine API (`exec`, `put_archive`), finding it by the Compose labels `com.docker.compose.project=data-visualization-agent` and `com.docker.compose.service=sandbox`.
- `sandbox` may call nothing: not the internet, not the proxy, not the database, not the host. Data enters and leaves it only through `workspace/`.
- Only `litellm` talks to `db`.
- The chart PNGs in `workspace/` are sent to Anthropic, through the proxy, by the reviewer.
- No container mounts the repository root, `.env` or the Docker socket.

## Data model

- `AgentState`: the LangGraph message list plus `approved` and `attempts`. It lives in memory for one run; nothing is persisted.
- Files in `workspace/`: the dataset, and the scripts and PNGs the agent writes. They stay after a run.
- The stack's Postgres database belongs to LiteLLM, which creates and migrates its schema; no code in this repository reads or writes it.

## Dependencies

Runtime: Python, managed with `uv` (`uv sync` to set up). `pyproject.toml` declares `requires-python = ">=3.10"`; the project's `.venv` and the sandbox image use Python 3.15.

| Declared dependency | Used by |
|---|---|
| `langgraph` | `src/main.py` (graph), `src/agents/agentstate.py` |
| `langchain-core` | agents and tools (messages, `@tool`, model interface) |
| `langchain-openai` | `src/main.py` (`ChatOpenAI` against the proxy) |
| `langchain` | not imported directly |
| `pydantic` | `src/main.py` (`SecretStr`), `src/agents/reviewer.py` (`VisualReview`) |
| `python-dotenv` | `src/main.py` (`load_dotenv()`) |
| `docker` | `src/tools/sandbox.py` |

Locked versions are in `uv.lock`. Development: `types-docker`. `pytest` is not declared; it is supplied with `uv run --with pytest`.

The stack needs Docker Engine with Compose v2 and the images set in `compose.yaml`.

## Configuration and secrets

- `.env` at the repository root is read by Docker Compose (variable substitution) and by `load_dotenv()` in `src/main.py`. It is git-ignored (ADR 0005).
- `env.example` lists the names: `LITELLM_MASTER_KEY`, `LITELLM_SALT_KEY`, `UI_USERNAME`, `UI_PASSWORD`, `POSTGRES_PASSWORD`, `ANTHROPIC_API_KEY`. It is not named `.env.example` because the project's permission rules deny reading `.env.*`.
- Each container receives only the variables `compose.yaml` gives it by name; Compose refuses to start if any is unset. `sandbox` receives none.
- `LITELLM_SALT_KEY` is set once. LiteLLM cannot rotate it in place.
- The host code reads only `LITELLM_MASTER_KEY`.

## Tests and checks

- Static tests in `tests/` read the repository files (`compose.yaml`, `litellm/config.yaml`, `env.example`, the README) and never touch Docker or `.env`. The configured check is `uv run --with pytest pytest`.
- The stack suite in `tests/stack/` is skipped unless `STACK_TESTS=1`; a person runs it with Docker and `.env`.
- There are no tests of `src/`.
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
- 0017: The proxy calls Anthropic with a pay-as-you-go API key
- 0018: The sandbox has the fixed container name sandbox (superseded by 0019)
- 0019: The sandbox is found by its Compose labels again
