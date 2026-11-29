---
id: 003/03
title: A knowledge tool call returns plain text, and every failure comes back as an error result
type: feature
size: M
risk: medium
ui: none
hitl: false
---
## Context
A caller of a tool returned by `load_knowledge_tools` always gets a tool message with text: the rows on success, the server's own message when the server reports an error, and a fixed sentence when the server does not answer. A tool node over these tools never ends a run because a knowledge call failed (ADR 0024). This covers the brief's check 3 and the result text that carries file name and page for check 1. Each call opens its own MCP session (ADR 0023).
## Acceptance criteria
- AC1: Given a server that answers When a returned tool is called Then the result is a `ToolMessage` with `status` `success` and a `str` content: the result's text blocks joined by newlines  — check: test
  | call | content |
  | --- | --- |
  | `search` with two rows | a string in which two JSON objects can be read, each with `file_name`, `page`, `text` and `distance` |
  | `list` with one PDF | a string that holds its `file_name` |
  | `search` with no rows | `No results.` |
  | `list` with no PDF | `No results.` |
- AC2: Given a server that answers with `isError=True` When a returned tool is called Then the result is a `ToolMessage` with `status` `error` and the server's own text as a `str`, and nothing is raised  — check: test
  | call | content |
  | --- | --- |
  | `search` with an empty `query` | `query must not be empty` |
  | `search` with `limit` 0 | `limit must be between 1 and 20` |
  | `search` during an embedding outage | text that names the embedding service |
- AC3: Given a call that fails for any other reason When a returned tool is called Then the result is a `ToolMessage` with `status` `error` and the content `The knowledge server did not answer (<exception type>). Continue without it.`, and nothing is raised  — check: test
  | failure | `<exception type>` |
  | --- | --- |
  | the call raises `ConnectionError` | `ConnectionError` |
  | no answer within `CALL_TIMEOUT_S` | `TimeoutError` |
- AC4: Given a `langgraph.errors.GraphBubbleUp` raised inside a call When a returned tool is called Then the same exception reaches the caller unchanged  — check: test
- AC5: Given a compiled graph whose only node is `ToolNode(tools)` over the returned tools, with its default error handling, and an AI message that calls `search` When it is run with `ainvoke` Then the run does not raise and the AI message is answered with one tool message  — check: test
  | `search` outcome | tool message |
  | --- | --- |
  | succeeds | the rows |
  | the server answers with an error | `status` `error` and the server's text |
  | the call raises `ConnectionError` | `status` `error` and the fixed sentence |
- AC6: Given the whole change When `uv run --with pytest pytest` runs Then it exits 0, item 02's tests included and unchanged  — check: command
## Edge cases
- The wrapped tools keep the name, description and argument schema of item 02; its locked test of them keeps passing.
- Two calls after one `load_knowledge_tools` both answer; nothing is kept open between them and discovery does not run again (ADR 0023).
- `list` and `search` called at the same time (`asyncio.gather`) both answer.
- `search` called without `limit` reaches the server without one, so the server's default of 5 applies.
- The content is never a list of content blocks, on success or on error (ADR 0024).
- The test of the tool node does not pass `handle_tool_errors`; the default must be enough.
- The installed `mcp` 2.3.0 sends each row as JSON indented over several lines; the text blocks are joined as they come and are not re-serialised. Tests read JSON objects from the string, not one per line.
- A result with no text blocks gives `No results.`.
## Out of scope
- Discovery and its warning (item 02, unchanged here).
- Giving the tools to the `Developer`, its prompt, and `src/main.py` (items 04 and 05).
- Retrying a failed call or reconnecting.
## Technical notes
Interfaces/contracts, in `src/tools/knowledge.py` (added to item 02's module):
```python
CALL_TIMEOUT_S = 90   # read when a tool is called, so a test can shorten it
```
The returned tools accept whatever `list_tools()` gives (LangChain tools with a coroutine only and `response_format="content_and_artifact"`) and are observed by `await tool.ainvoke({"type": "tool_call", "name": …, "args": …, "id": …})`, which returns a `ToolMessage`. Outcome table: success gives `success` and the text blocks joined by `\n` (`No results.` if none); `isError=True` gives `error` and the server's text; any other exception, or no answer within `CALL_TIMEOUT_S`, gives `error` and the fixed sentence; `GraphBubbleUp` passes through. Tests use the real `MCPAdapter` over a stand-in `MCPServer` (rows with `file_name`, `page`, `text`, `distance`; the three `ToolError` texts of `knowledge/server.py`) for success and server errors, and a fake adapter with `StructuredTool`s whose coroutine raises or never returns for the other failures, with `CALL_TIMEOUT_S` shortened.
Files expected to change: `src/tools/knowledge.py`, `tests/test_knowledge_tool_results.py` (new)
Existing tests expected to change: none
Dependencies to add: none
Docs to update: none (item 06)
## Manual checks
none (no step needs the running stack)

<!-- sdlc:built-from {"slice":"ac322432c410"} -->
