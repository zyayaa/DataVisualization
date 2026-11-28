---
id: 0014
title: knowledge is its own uv project and image
status: accepted
epic: 002
supersedes:
---
## Context
The brief requires Python managed with `uv`, and that all of the service's code and configuration live under `knowledge/`, with nothing in `src/`. The root project holds the host agent's dependencies (LangChain, LangGraph, the Docker SDK), which the service does not need. The repository's check runs `uv run --with pytest pytest` at the root, in the root environment, and collects every test there.
## Decision
`knowledge/` is a separate `uv` project: `knowledge/pyproject.toml` declares `mcp`, `pypdf` and `psycopg`, locked in `knowledge/uv.lock`. `knowledge/Dockerfile` starts from `python:3.15-slim` (the sandbox's base), installs `libpq5` and `uv` (with `pip`), copies the project and runs `uv sync --frozen`. The root `pyproject.toml` and `uv.lock` are unchanged. `knowledge/core.py` imports only the standard library, so tests in `tests/` can import it from the root environment; code that needs the service's dependencies is checked by the stack suite.
## Alternative rejected
Make `knowledge` a member of a `uv` workspace rooted at the repository, with one shared lock. One lock and one `uv sync` would cover both. It lost because the root `pyproject.toml` and `uv.lock` would change for a service the host never runs, the image would need the root files and thus code outside `knowledge/`, and the root check still would not install the member's dependencies unless its command changes, which only the user may do.
## Consequences
- The image holds only the service's dependencies.
- Two lock files to keep up to date. `.sdlc.json` lists only the root `pyproject.toml` and `uv.lock` as dependency files; the user may want to add the new ones.
- Unit tests of extraction, embedding and database code cannot run in the root check; they are kept small and that logic is covered by stack tests.
- The base image is Python 3.15; a dependency without a 3.15 build would block the image.
