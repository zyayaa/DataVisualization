---
id: 003/05
title: The agent loads the knowledge tools at startup from `KNOWLEDGE_MCP_URL`, runs asynchronously, and still runs when the server is down
type: feature
size: M
risk: high
ui: none
hitl: true
---
## Context
`uv run python src/main.py` loads the knowledge tools from the URL in `KNOWLEDGE_MCP_URL` and calls the proxy at the URL in `LITELLM_BASE_URL`, both optional with today's values as defaults (ADR 0025). The developer gets the tools, and every message of the run is printed, knowledge calls and results included. When the server cannot be reached, the agent prints one warning that names the URL and runs through the developer and the reviewer to the end with the three sandbox tools. The graph runs through `asyncio.run` and `astream`; nodes and sandbox tools stay synchronous (ADR 0022). This covers the brief's checks 1, 2, 5 and 6, and, by the human step, 3 and 4 on the live stack. It is high risk because the master key goes to a URL read from the environment and PDF text newly reaches Anthropic.
## Acceptance criteria
- AC1: Given a child run of `src/main.py` with the stand-ins and `KNOWLEDGE_MCP_URL` set to a loopback address where nothing listens When it finishes Then it exits 0, its standard output holds exactly one line that starts with `[WARNING] Knowledge MCP server not reachable at <that address> (`, that line comes before the first printed message, and the output ends with the Reviewer's `[INFO] Maximum visual review attempts reached. Ending process.` after ten reviews  — check: test
- AC2: Given that run When the chat endpoint's recorded requests are read Then every model request reaches the endpoint named by `LITELLM_BASE_URL`, at `/v1/chat/completions`, with the child's `LITELLM_MASTER_KEY` as the bearer token and the model `haiku`, and offers exactly the tools `list_workspace_files`, `save_python_script` and `execute_command`  — check: test
- AC3: Given that run and a developer turn that calls `list_workspace_files` twice When the output is read Then both results come back and both tool messages are printed: `stub-listing-1` and `stub-listing-2` each appear exactly once  — check: test
- AC4: Given `main` imported in a child process with `LITELLM_MASTER_KEY` set When the import finishes Then no run starts and no endpoint is called, `main.main` is a coroutine function, and `main.knowledgeMcpUrl` and `main.litellmUrl` come from the environment  — check: test
  | environment | value |
  | --- | --- |
  | `KNOWLEDGE_MCP_URL` empty | `knowledgeMcpUrl == http://127.0.0.1:8765/mcp` |
  | `LITELLM_BASE_URL` empty | `litellmUrl == http://localhost:4000/v1` |
  | `KNOWLEDGE_MCP_URL=http://127.0.0.1:9/mcp` | `knowledgeMcpUrl` is that value |
  | `LITELLM_BASE_URL=http://127.0.0.1:9/v1` | `litellmUrl` is that value |
- AC5: Given `env.example` When it is read Then it holds the design's four lines, in order and verbatim, each explaining comment directly above `# KNOWLEDGE_MCP_URL=http://127.0.0.1:8765/mcp` and `# LITELLM_BASE_URL=http://localhost:4000/v1`, and it defines no new name  — check: test
- AC6: Given `STACK_TESTS` unset When pytest runs on `tests/stack/test_agent_knowledge.py` Then it exits 0, runs no test, and reports as skipped the test `test_agent_run_prints_a_knowledge_search_with_file_and_page`  — check: test
- AC7: Given the epic branch When the files the design lists as not touched are compared with the base branch Then `src/agents/reviewer.py`, `src/agents/agentstate.py`, `src/tools/sandbox.py`, `src/tools/filesystem.py`, `src/tools/shell.py`, `knowledge/`, `compose.yaml` and `litellm/config.yaml` are unchanged  — check: command
- AC8: Given the whole change When `uv run --with pytest pytest` runs Then it exits 0, epic 001's tests of `env.example` included and unchanged  — check: command
## Edge cases
- An unset variable means the default, like an empty one (`os.getenv(...) or default`). The tests use the empty form, because `load_dotenv()` never overrides a variable that is set, even to the empty string, so a local `.env` cannot change the outcome.
- `LITELLM_MASTER_KEY` unset or empty still raises `ValueError` at import, as today.
- The master key is sent only as the API key of the chat client. It is never printed, and the warning shows the URL and an exception class only. No test prints the child's environment.
- The child run must end by itself after the failed discovery: no task of the MCP client keeps the process alive, and the run needs no retry.
- The graph keeps its three nodes and its edges, `recursion_limit=100` and the fixed request; `ToolNode(developerAgent.tools)` keeps its default error handling.
- The synchronous nodes and sandbox tools run under `astream` unchanged (ADR 0022); the two-call turn of AC3 shows it.
- The child runs from an empty temporary folder, so `./workspace/*.png` matches nothing and the Reviewer never calls the model; the ten reviews are still counted.
- The stack test costs one full agent run on `haiku`. It removes the PDF it dropped (fixture `drop_pdf`) and leaves the agent's scripts and PNGs in `workspace/`, which is git-ignored.
- Epic 001's `test_ac17` and `test_ac19` skip comment lines, so the new `env.example` lines leave them green.
- Live (person): with the server up, the developer's tools are the three sandbox tools plus `search` and `list`, and the Reviewer's request carries no tools.
- If AC7's base branch moves on those paths while the epic is built, the command fails without a fault of this item.
## Out of scope
- The tools, the discovery and the result handling (items 02 and 03) and the developer's prompt (item 04): this item only wires them.
- README and `CLAUDE.md` (item 06).
- Making the request configurable, any CLI option, reconnecting during a run, or any change to the Reviewer.
- Starting the stack in the pipeline: no worker can read `.env` or start Docker, the proxy or Ollama.
## Technical notes
Interfaces/contracts, in `src/main.py`:
```python
litellmUrl = os.getenv("LITELLM_BASE_URL") or "http://localhost:4000/v1"          # module level, after load_dotenv()
knowledgeMcpUrl = os.getenv("KNOWLEDGE_MCP_URL") or "http://127.0.0.1:8765/mcp"   # module level
async def main() -> None: ...
if __name__ == "__main__":
    asyncio.run(main())
```
`main()` does, in order: build the `ChatOpenAI` client at `litellmUrl`; `await load_knowledge_tools(knowledgeMcpUrl)` (item 02); `Developer(llm, knowledge_tools)` (item 04) and `Reviewer(llm)`; build the same graph as today; iterate `graph.astream(..., stream_mode="values")` with the same request and `recursion_limit=100`; print the warning (if any) before the first message, then every message each step adds, each once. `env.example` gets the design's four lines: `# Optional: URL of the knowledge MCP server the agent calls. Uncomment to change it.`, `# KNOWLEDGE_MCP_URL=http://127.0.0.1:8765/mcp`, `# Optional: URL of the LiteLLM proxy the agent calls. Uncomment to change it.`, `# LITELLM_BASE_URL=http://localhost:4000/v1`.
Stand-ins (written by the test author; no Docker, no secret, loopback only):
- Stub `docker`: a `docker.py` in a temporary folder placed first on the child's `PYTHONPATH`; `from_env()` returns a client whose `containers.list(...)` returns one container and whose `exec_run(...)` returns `(0, b"stub-listing-<n>")`, `n` counting the calls.
- Chat endpoint: an HTTP server on a free loopback port that answers `POST /v1/chat/completions` in the OpenAI format and records each request's path, `Authorization` header and JSON body. Its first answer is an assistant message with two tool calls of `list_workspace_files`; every later answer is the plain text `done`.
- Child run: `sys.executable <repo>/src/main.py`, with an empty temporary folder as working directory, and an environment that sets `LITELLM_MASTER_KEY=sk-test-…`, `LITELLM_BASE_URL` (the chat endpoint, ending in `/v1`), `KNOWLEDGE_MCP_URL` (a loopback port the test opened and closed) and `PYTHONPATH`.
Stack module (implementer writes it to this contract; it is not locked): `tests/stack/test_agent_knowledge.py`, test `test_agent_run_prints_a_knowledge_search_with_file_and_page`. It drops a PDF with `drop_pdf` and waits up to 120 s until `list` (fixture `mcp`) names it; runs `sys.executable src/main.py` from the repository root with a 45-minute limit and prints its whole output; asserts exit code 0, no line starting with `[WARNING] Knowledge MCP server not reachable`, and a tool call named `search` plus a `search` tool message whose text holds `"file_name"` and `"page"`. It never prints an environment or a `.env` value. A person runs `STACK_TESTS=1 uv run --with pytest pytest tests/stack/test_agent_knowledge.py -v -s`.
Risk to watch: the run-test harness is written before the code exists; a fault in it costs a fix round or a `BLOCKED`. The size is near the ceiling; if it overruns, the stack module and its skip test (AC6) move to a later item with the human step.
Files expected to change: `src/main.py`, `env.example`, `tests/test_agent_run.py` (new), `tests/stack/test_agent_knowledge.py` (new)
Existing tests expected to change: none
Dependencies to add: none
Docs to update: none (item 06)
## Manual checks
none (the human step covers the running stack)
## Human step
When the item pauses for you, on the item's branch, with Docker running, your Ollama on port 11435 with `nomic-embed-text` pulled, and at least one PDF in `knowledge/pdfs/`:
1. Run `docker compose up -d`, then `STACK_TESTS=1 uv run --with pytest pytest tests/stack/test_agent_knowledge.py -v -s`. It is one full agent run on `haiku` (minutes, and tokens) and must pass (brief check 1).
2. In its output, read the developer's final summary: it names the PDF file and page of each guideline it took, or says it took none (check 4), and the run ended on approval or after ten reviews (check 5).
3. Run `docker compose stop knowledge`, then `uv run python src/main.py`: one `[WARNING]` line names `http://127.0.0.1:8765/mcp` and the developer starts working; let it finish or stop it with Ctrl-C once you have seen that, then run `docker compose start knowledge` (check 2).
4. Stop your Ollama and run the agent again: a `search` result is the embedding-service error and the developer goes on working; start Ollama again (check 3).
5. Merge only if all of that holds. Otherwise tell the session what failed, pasting only the output lines that show it, never `.env`.

<!-- sdlc:built-from {"slice":"1d046f0a0b65"} -->
