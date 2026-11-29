---
id: 0022
title: Run the graph with astream; nodes stay synchronous
status: accepted
epic: 003
supersedes:
---
## Context
The brief's External fact "Can MCP tools loaded as LangChain tools be called synchronously?" says no: the adapted tools have a coroutine only, so the graph has to run through `ainvoke` or `astream`. Today `src/main.py` runs `graph.stream`, the two nodes call `llm.invoke`, and the three sandbox tools are synchronous functions that block on Docker.

The installed versions already run synchronous code inside an asynchronous run: `langgraph` 1.2.24 runs a node that has no coroutine in an executor thread (`langgraph/_internal/_runnable.py`), and `langchain-core` does the same for a tool that has no coroutine (`langchain_core/tools/structured.py`).

The loop in `src/main.py` prints only the last message of each step. A tool step that answers several calls adds several messages, so a `search` result could go unprinted, which check 1 of the brief needs to see.
## Decision
- `src/main.py` moves its run into `async def main()`, started with `asyncio.run(main())` under the existing `if __name__ == "__main__"` guard, and iterates `graph.astream(..., stream_mode="values")`.
- `Developer.node`, `Reviewer.node`, both `next` functions and the three sandbox tools stay synchronous and unchanged.
- The loop prints every message a step adds, not only the last one.
## Alternative rejected
- Keep `graph.stream` and give each knowledge tool a synchronous function that runs its coroutine with `asyncio.run`. The entry point would not change. It lost because it adds a bridge per tool and starts an event loop for every call inside the tool node's worker thread, to avoid a change of a few lines in `src/main.py`.
- Make both nodes coroutines that call `llm.ainvoke`. It lost because nothing needs it, and it would change the Reviewer, which the brief leaves as it is.
## Consequences
- The run command stays `uv run python src/main.py`.
- The synchronous nodes and sandbox tools run in threads, so a 30-second sandbox command does not block the event loop.
- Parallel tool calls all appear in the output.
- Any tool added later may be synchronous or asynchronous.
