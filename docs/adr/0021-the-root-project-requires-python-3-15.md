---
id: 0021
title: The root project requires Python 3.15
status: proposed
epic: 003
supersedes:
---
## Context
ADR 0020 changes a root dependency, so `uv.lock` is locked again. The root `pyproject.toml` declares `requires-python = ">=3.10"`, and `uv.lock` is therefore resolved for every Python from 3.10 up: it forks at 3.11 and carries `langchain` 1.4.10 for the older branch next to 1.5.2.

The brief's constraint is "Python `>=3.15` in the root `uv` project's `.venv`", and `CLAUDE.md` already says the file requires `>=3.15`. The brief's External fact "Does `langchain[mcp]` work with `mcp` 2.x, Streamable HTTP and the project's pins on Python 3.15?" checked the resolution for Python 3.15 only. Nothing checked says that `langchain[mcp]` and `fastmcp` resolve on Python 3.10 to 3.14, or that the older `langchain` branch has the same `langchain.mcp` API.
## Decision
The root `pyproject.toml` declares `requires-python = ">=3.15"`, as `knowledge/pyproject.toml` does, and `uv.lock` is locked for it in the same change as ADR 0020.
## Alternative rejected
Leave `>=3.10` and let `uv lock` resolve `langchain[mcp]` for every Python from 3.10 up. It changes one line less. It lost because that resolution is not among the checked facts and could fail or pick an older `langchain` with another MCP API on a Python that no environment of this project uses.
## Consequences
- The lock is the resolution the brief checked. Its forks for older Pythons disappear, so the lock file shrinks.
- `pyproject.toml`, `CLAUDE.md`, the brief and the knowledge project agree on the Python version.
- The project can no longer be set up on Python 3.10 to 3.14. The `.venv` and the sandbox image already use 3.15.
