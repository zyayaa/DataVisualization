---
id: 0024
title: Knowledge tools return text and never raise
status: accepted
epic: 003
supersedes:
---
## Context
A knowledge call that fails during a run must not crash it: the developer receives the error as that tool's result and goes on (check 3 of the brief, A3).

- The brief's External fact "What reaches the model when an MCP tool returns an error?" says a result with `isError=True` becomes a `ToolMessage(status="error")`, and a transport failure raises.
- The `ToolNode` of the installed `langgraph-prebuilt` 1.1.3 re-raises every exception except invalid tool arguments by default (`_default_handle_tool_errors`), so a raised transport failure would end the run.
- The sandbox tools rely on that default: when the stack is down, `sandbox()` raises a clear error (ADR 0019) and the run stops.
- The brief's External fact "What does the model see from a tool that returns a list (`structuredContent` `{"result": [...]}`)?" says the adapter passes the text content, one JSON row per text block. The adapted tool hands these over as a list of content blocks. Every tool result that goes through `ChatOpenAI`, the proxy and Anthropic today is a plain string.
## Decision
`src/tools/knowledge.py` wraps each adapted tool in a tool with the same name, description and argument schema:

- A successful call returns one string: the text blocks joined by newlines (for `search`, one JSON row per line), or `No results.` when there is no text.
- A result with `isError=True` is an error result that carries the server's own text.
- Any other exception, or no answer within 90 seconds, is an error result: `The knowledge server did not answer (<exception type>). Continue without it.`
- The tool node stays `ToolNode(developer.tools)` with its default error handling.
## Alternative rejected
Pass the adapted tools as they are and build the node as `ToolNode(tools, handle_tool_errors=True)`. It is one argument instead of a wrapper. It lost because the setting applies to every tool of the node: a stopped sandbox would no longer stop the run with its clear error but would hand the model an error on every call until the review limit, at the cost of model calls. It would also send results to the model as lists of content blocks, a shape nothing in this stack has carried so far.
## Consequences
- The error handling of the knowledge calls can be tested without Docker and without a graph.
- The sandbox tools fail as they do today.
- The structured content of a result is dropped; nothing reads it.
- A server that hangs costs at most 90 seconds per call. The limit sits above the 60 seconds the knowledge service allows its embedding request.
