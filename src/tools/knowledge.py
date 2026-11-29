import asyncio

from langchain.mcp import MCPAdapter
from langchain_core.tools import BaseTool, StructuredTool, ToolException
from langgraph.errors import GraphBubbleUp

KNOWLEDGE_TOOL_NAMES = ("search", "list")
DISCOVERY_TIMEOUT_S = 10  # read when load_knowledge_tools runs, so a test can shorten it
CALL_TIMEOUT_S = 90  # read when a tool is called, so a test can shorten it


async def _discover(url: str) -> list[BaseTool]:
    adapter = MCPAdapter(url)
    tools = [t for t in await adapter.list_tools() if t.name in KNOWLEDGE_TOOL_NAMES]
    if not tools:
        raise LookupError(f"no tool named {' or '.join(KNOWLEDGE_TOOL_NAMES)}")
    return [_plain_text(t) for t in tools]


def _text(content) -> str:
    blocks = [content] if isinstance(content, str) else content
    texts = [b if isinstance(b, str) else b["text"] for b in blocks if isinstance(b, str) or b.get("type") == "text"]
    return "\n".join(texts) or "No results."


def _plain_text(tool: BaseTool) -> BaseTool:
    """Wrap `tool` so a call always gives a ToolMessage with str content; see ADR 0024."""

    async def call(**args) -> str:
        try:
            message = await asyncio.wait_for(
                tool.ainvoke({"type": "tool_call", "name": tool.name, "args": args, "id": "knowledge-call"}),
                timeout=CALL_TIMEOUT_S,
            )
        except GraphBubbleUp:
            raise
        except Exception as e:
            raise ToolException(f"The knowledge server did not answer ({type(e).__name__}). Continue without it.")
        if message.status == "error":
            raise ToolException(_text(message.content))
        return _text(message.content)

    return StructuredTool(
        name=tool.name,
        description=tool.description,
        args_schema=tool.args_schema,
        coroutine=call,
        handle_tool_error=str,
    )


async def load_knowledge_tools(url: str) -> list[BaseTool]:
    """The `search` and `list` tools of the server at `url`; one warning line and [] on any failure."""
    try:
        return await asyncio.wait_for(_discover(url), timeout=DISCOVERY_TIMEOUT_S)
    except Exception as e:
        print(
            f"[WARNING] Knowledge MCP server not reachable at {url} ({type(e).__name__}); "
            "running without the knowledge tools."
        )
        return []
