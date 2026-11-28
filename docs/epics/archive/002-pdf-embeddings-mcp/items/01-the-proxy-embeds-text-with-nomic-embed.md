---
id: 002/01
title: The proxy embeds text with `nomic-embed-text` and the stack runs a separate pgvector database
type: feature
size: S
risk: high
ui: none
hitl: true
---
## Context
Adds the two things every later item rests on. The LiteLLM proxy gets an embedding alias `nomic-embed-text`, routed to the user's Ollama at `host.docker.internal:11435`, so a caller with the master key gets a 768-value vector from `POST http://127.0.0.1:4000/v1/embeddings`. Compose also gets a `vectordb` service (pgvector, healthy, no published port) on its own volume `knowledge_pgdata`, with its password `KNOWLEDGE_DB_PASSWORD` from `.env`. LiteLLM's `db` and `litellm_pgdata` are untouched and the sandbox cannot reach the new database. It is high risk because it adds a secret and a database.
## Acceptance criteria
- AC1: Given `compose.yaml` When it is parsed Then `vectordb` has image exactly `pgvector/pgvector:0.8.7-pg16`, `POSTGRES_USER` `knowledge`, `POSTGRES_DB` `knowledge`, `POSTGRES_PASSWORD` equal to `${KNOWLEDGE_DB_PASSWORD:?…}`, no `ports`, and `KNOWLEDGE_DB_PASSWORD` is interpolated in no service other than `vectordb` and `knowledge`  — check: test
- AC2: Given `compose.yaml` When it is parsed Then the named volume `knowledge_pgdata` is declared, is mounted at `/var/lib/postgresql/data` by `vectordb` and by no other service, and `vectordb` does not mount `litellm_pgdata`  — check: test
- AC3: Given `compose.yaml` When it is parsed Then `vectordb` declares a health check whose test is `pg_isready -U knowledge -d knowledge`, with interval 5s, timeout 5s and 10 retries  — check: test
- AC4: Given `env.example` When it is read Then it defines `KNOWLEDGE_DB_PASSWORD` with a comment line directly above it and a placeholder of letters, digits, `-` and `_` only  — check: test
- AC5: Given `litellm/config.yaml` When it is parsed Then the model aliases are exactly `haiku` and `nomic-embed-text`, `haiku` is unchanged, and `nomic-embed-text` maps to `model: ollama/nomic-embed-text` with `api_base: http://host.docker.internal:11435` and carries no `api_key`  — check: test
- AC6: Given `STACK_TESTS` is unset When pytest runs `tests/stack/test_vectordb.py` Then it exits 0, runs no test, and reports as skipped the six tests `test_vectordb_is_healthy`, `test_vector_extension_is_available`, `test_vectordb_publishes_no_port`, `test_databases_use_separate_volumes`, `test_sandbox_cannot_reach_vectordb` and `test_proxy_embeds_with_768_values`  — check: test
- AC7: Given `STACK_TESTS` is unset When `uv run --with pytest pytest` runs Then it exits 0, with epic 001's tests included and only the one declared under Technical notes amended  — check: command
## Edge cases
- Epic 001's `test_ac17` (env names equal the interpolated names) and `test_ac10` (every interpolation is `${NAME:?message}`) keep passing with the new name.
- Epic 001's `test_ac26` forbids config keys containing `forward`, `system` or `user-agent`; the new alias uses none.
- `sandbox` is not touched; its static tests keep passing.
- Live (person): an existing `.env` without `KNOWLEDGE_DB_PASSWORD` makes `docker compose up` refuse to start, naming the variable. That is intended.
- Live (person): the first embedding call after Ollama loads the model can take tens of seconds; the stack test allows 120 s.
- Live (person): Ollama is not running. `test_proxy_embeds_with_768_values` fails; the person starts Ollama and reruns. It is not a code fault.
## Out of scope
- The `knowledge` service, its image and its schema (item 03).
- Any ingestion, chunking or MCP tool (items 02, 04, 05).
- README and `CLAUDE.md` changes (item 05).
- Pulling or managing the model: it is already on the user's Ollama and the stack never pulls it.
## Technical notes
Interfaces/contracts: the alias entry in `litellm/config.yaml` is `model_name: nomic-embed-text` with `litellm_params: {model: ollama/nomic-embed-text, api_base: http://host.docker.internal:11435}`. `vectordb` and the volume are as in `design.md`, "Compose". Stack tests in `tests/stack/test_vectordb.py` use the existing `docker_compose` fixture, are named as in the plan's stack-suite contract (slice 01 rows), are not locked, and use no `.env` value in an assertion, a test id or a log line. `test_proxy_embeds_with_768_values` posts model `nomic-embed-text`, input `search_document: hello`, with the master key, allows 120 s, and expects 200 and one vector of 768 numbers. The `knowledge` service block is not added here, so `compose.yaml` interpolates `KNOWLEDGE_DB_PASSWORD` in `vectordb` only until item 03.
Files expected to change: `compose.yaml`, `env.example`, `litellm/config.yaml`, `tests/test_claude_setup.py`, `tests/test_knowledge_stack_files.py` (new), `tests/stack/test_vectordb.py` (new)
Existing tests expected to change: `tests/test_claude_setup.py`: `test_config_maps_each_alias_to_an_anthropic_model_with_the_key` asserts the alias set is exactly `{"haiku"}` and that every alias maps to `anthropic/claude-…` with the Anthropic key. It is narrowed to the aliases other than `nomic-embed-text`, so `haiku` keeps exactly its current checks.
Dependencies to add: none (the image `pgvector/pgvector:0.8.7-pg16` is listed in the design's "New dependencies")
Docs to update: none (README and `CLAUDE.md` in item 05)
## Manual checks
none (what needs the running stack is the human step)
## Human step
When the item pauses for you, on the item's branch, with your Ollama listening on port 11435 and `nomic-embed-text` pulled: (1) add `KNOWLEDGE_DB_PASSWORD` to `.env` (letters, digits, `-`, `_`); (2) run `docker compose up -d`, then `STACK_TESTS=1 uv run --with pytest pytest tests/stack -v`; (3) log in at `http://127.0.0.1:4000/ui` and see your LiteLLM settings still there, and see that `docker volume ls` shows both `data-visualization-agent_litellm_pgdata` and `data-visualization-agent_knowledge_pgdata`; (4) merge only if all of that holds, otherwise tell the session what failed, pasting only the pytest summary. Never paste `.env`, `docker compose config` or `docker inspect` output.

<!-- sdlc:built-from {"slice":"c6847261eceb"} -->
