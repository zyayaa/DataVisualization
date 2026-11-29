---
id: 0025
title: Two optional URL settings, commented in env.example
status: proposed
epic: 003
supersedes:
---
## Context
The agent must read the knowledge MCP URL and the LiteLLM proxy URL from environment variables. Both are optional and fall back to today's values, and the design picks the names (A6). The brief's constraints say they are plain settings, not secrets, and that `env.example` lists them.

The agent runs on the host, so `compose.yaml` never interpolates these names. The locked static test `test_ac17_env_example_names_equal_compose_interpolations` requires the names defined in `env.example` to equal the names interpolated in `compose.yaml`; it and `test_ac19` skip comment lines. The knowledge service already names its one URL setting `KNOWLEDGE_EMBEDDINGS_URL`.
## Decision
- `KNOWLEDGE_MCP_URL`, default `http://127.0.0.1:8765/mcp`.
- `LITELLM_BASE_URL`, default `http://localhost:4000/v1`. It is the value given to `ChatOpenAI(base_url=…)`, so it includes `/v1`.
- `src/main.py` reads both after `load_dotenv()`. An unset or empty variable means the default.
- `env.example` lists each as a commented line that shows the default, under a comment line that explains it:
  `# KNOWLEDGE_MCP_URL=http://127.0.0.1:8765/mcp` and `# LITELLM_BASE_URL=http://localhost:4000/v1`.
- `compose.yaml` is not changed, and no container receives either variable.
## Alternative rejected
Active `NAME=value` lines in `env.example`, with the locked test amended to leave host-only settings out of its comparison. The names would then be found by the test fixtures. It lost because it amends a locked test for a matter of form, makes two optional settings look required, and copies the defaults into every `.env` made with `cp env.example .env`, where a later change of a default would not reach them.
## Consequences
- The locked tests of `env.example` hold unchanged.
- A `.env` made before this epic keeps working with no edit.
- A misspelt variable name silently means the default. The warning of ADR 0023 shows the URL in use only when the server cannot be reached.
- `KNOWLEDGE_EMBEDDINGS_URL` is read in the `knowledge` container and `KNOWLEDGE_MCP_URL` on the host; the README has to say which is which.
