import asyncio

from langchain.mcp import MCPAdapter
from langchain_core.tools import BaseTool

KNOWLEDGE_TOOL_NAMES = ("search", "list")
DISCOVERY_TIMEOUT_S = 10  # read when load_knowledge_tools runs, so a test can shorten it


async def _discover(url: str) -> list[BaseTool]:
    adapter = MCPAdapter(url)
    tools = [t for t in await adapter.list_tools() if t.name in KNOWLEDGE_TOOL_NAMES]
    if not tools:
        raise LookupError(f"no tool named {' or '.join(KNOWLEDGE_TOOL_NAMES)}")
    return tools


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
