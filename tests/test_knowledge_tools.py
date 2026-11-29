"""Tests for item 003/02: `load_knowledge_tools` finds `search` and `list` once, or warns and returns [].

`src/` is put on `sys.path` here; coroutines run with `asyncio.run`. A real
`MCPServer` shaped like `knowledge/server.py` is handed in-process to the real
`langchain.mcp.MCPAdapter`; failures of discovery use a fake adapter. These
tests never call the returned tools and assert nothing about their class
(item 03 wraps them). Each test names its criterion (ACn); edge cases are
folded into the test of the criterion they belong to.
"""

import ast
import asyncio
import importlib
import pathlib
import re
import socket
import sys
import time

import pytest

SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import tools.knowledge as knowledge  # noqa: E402

from langchain.mcp import MCPAdapter as RealMCPAdapter  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402

SEARCH_DOC = "Closest PDF chunks to a phrase, closest first: file name, 1-based page, text and cosine distance."
LIST_DOC = "List the embedded PDFs: file name, pages, chunks and embedding time."
OTHER_DOC = "A tool the agent must not get."
TYPE_NAME = r"[A-Za-z_][A-Za-z0-9_]*"


def _stand_in(*names: str) -> MCPServer:
    """An `MCPServer` built like `knowledge/server.py`, listing only the tools in `names`."""
    server = MCPServer("knowledge")
    if "list" in names:

        @server.tool(name="list")
        def list_documents() -> list[dict]:
            """List the embedded PDFs: file name, pages, chunks and embedding time."""
            return [{"file_name": "a.pdf", "pages": 1, "chunks": 1, "embedded_at": "2026-01-01T00:00:00+00:00"}]

    if "search" in names:

        @server.tool(name="search")
        def search(query: str, limit: int = 5) -> list[dict]:
            """Closest PDF chunks to a phrase, closest first: file name, 1-based page, text and cosine distance."""
            return [{"file_name": "a.pdf", "page": 1, "text": query, "distance": 0.1}][:limit]

    if "other" in names:

        @server.tool(name="other")
        def other() -> str:
            """A tool the agent must not get."""
            return "other"

    return server


class _Recorder:
    """Stands in for `tools.knowledge.MCPAdapter`: records each `MCPAdapter(url)` and `list_tools()`."""

    def __init__(self, list_tools):
        self.urls: list[str] = []
        self.list_calls = 0
        self._list_tools = list_tools

    def __call__(self, url):
        self.urls.append(url)
        recorder = self

        class _Adapter:  # only `list_tools()`: the module relies on nothing else of the adapter
            async def list_tools(self):
                recorder.list_calls += 1
                return await recorder._list_tools()

        return _Adapter()


def _serving(server: MCPServer) -> _Recorder:
    return _Recorder(lambda: RealMCPAdapter(server).list_tools())


async def _raise_runtime_error():
    raise RuntimeError("discovery failed")


async def _never_return():
    await asyncio.Event().wait()


def _closed_loopback_url() -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}/mcp"


def _load(url: str, limit_s: float):
    """Await `load_knowledge_tools(url)`; return (tools, tasks left behind, seconds); fail if it hangs."""

    async def run():
        start = time.monotonic()
        try:
            result = await asyncio.wait_for(knowledge.load_knowledge_tools(url), timeout=limit_s)
        except TimeoutError:
            pytest.fail(f"load_knowledge_tools({url!r}) did not end within {limit_s} s")
        elapsed = time.monotonic() - start
        await asyncio.sleep(0)
        left = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
        return result, left, elapsed

    return asyncio.run(run())


def _json_schema(tool) -> dict:
    schema = tool.args_schema
    if schema is None:
        return {}
    return schema if isinstance(schema, dict) else schema.model_json_schema()


# (row id, url, adapter factory or None for the real adapter, expected `<exception type>` or None for any type)
AC1_ROWS = [
    ("closed-loopback-port-real-adapter", _closed_loopback_url(), None, None),
    ("not-a-url", "not a url", None, "ValueError"),
    ("ftp-url", "ftp://127.0.0.1/mcp", None, "ValueError"),
    ("discovery-raises-RuntimeError", "http://127.0.0.1:8765/mcp", lambda: _Recorder(_raise_runtime_error), "RuntimeError"),
    ("discovery-never-finishes", "http://127.0.0.1:8765/mcp", lambda: _Recorder(_never_return), "TimeoutError"),
    ("server-lists-only-other", "http://127.0.0.1:8765/mcp", lambda: _serving(_stand_in("other")), None),
]


@pytest.mark.parametrize(("row", "url", "factory", "expected_type"), AC1_ROWS, ids=[r[0] for r in AC1_ROWS])
def test_ac1_unloadable_tools_warn_once_and_return_empty(row, url, factory, expected_type, monkeypatch, capsys):
    """AC1 (+ edge cases: one line and no traceback on stdout; one `MCPAdapter(url)` and one `list_tools()`;
    the closed port ends and leaves no client task; a server with neither tool is a failure)."""
    recorder = factory() if factory else None
    if recorder is not None:
        monkeypatch.setattr(knowledge, "MCPAdapter", recorder)
    timeout_s = 0.5 if row == "discovery-never-finishes" else 5
    monkeypatch.setattr(knowledge, "DISCOVERY_TIMEOUT_S", timeout_s)

    tools, left, elapsed = _load(url, limit_s=timeout_s + 10)

    out = capsys.readouterr().out
    assert tools == [], f"[{row}] load_knowledge_tools returned {tools!r}, not []"
    type_pattern = re.escape(expected_type) if expected_type else TYPE_NAME
    line = (
        rf"\[WARNING\] Knowledge MCP server not reachable at {re.escape(url)} \({type_pattern}\); "
        r"running without the knowledge tools\.\n"
    )
    assert re.fullmatch(line, out), f"[{row}] standard output was {out!r}"
    assert left == [], f"[{row}] tasks outlived the failed discovery: {left}"
    if recorder is not None:
        assert recorder.urls == [url], f"[{row}] MCPAdapter was built with {recorder.urls}"
        assert recorder.list_calls == 1, f"[{row}] list_tools() was awaited {recorder.list_calls} times"
    if row == "discovery-never-finishes":
        assert elapsed < timeout_s + 5, f"[{row}] the shortened DISCOVERY_TIMEOUT_S was not honoured ({elapsed:.1f} s)"


AC2_ROWS = [
    ("search-list-other", ("search", "list", "other"), ["list", "search"]),
    ("search-only", ("search",), ["search"]),
]


@pytest.mark.parametrize(("row", "listed", "returned"), AC2_ROWS, ids=[r[0] for r in AC2_ROWS])
def test_ac2_answering_server_gives_only_the_knowledge_tools_silently(row, listed, returned, monkeypatch, capsys):
    """AC2 (+ edge cases: one `MCPAdapter(url)` and one `list_tools()`; no adapter context or task left open)."""
    assert tuple(knowledge.KNOWLEDGE_TOOL_NAMES) == ("search", "list")
    url = "http://127.0.0.1:8765/mcp"
    recorder = _serving(_stand_in(*listed))
    monkeypatch.setattr(knowledge, "MCPAdapter", recorder)

    tools, left, _ = _load(url, limit_s=30)

    out = capsys.readouterr().out
    names = sorted(t.name for t in tools)
    assert names == returned, f"[{row}] the server listed {list(listed)}; load_knowledge_tools returned {names}"
    assert out == "", f"[{row}] standard output was {out!r}"
    assert recorder.urls == [url], f"[{row}] MCPAdapter was built with {recorder.urls}"
    assert recorder.list_calls == 1, f"[{row}] list_tools() was awaited {recorder.list_calls} times"
    assert left == [], f"[{row}] tasks outlived the discovery: {left}"


def test_ac3_tools_keep_the_servers_name_description_and_arguments(monkeypatch):
    """AC3: `search(query: str, limit: int = 5)` and `list()` keep the server's name, description and schema."""
    monkeypatch.setattr(knowledge, "MCPAdapter", _serving(_stand_in("search", "list")))

    tools, _, _ = _load("http://127.0.0.1:8765/mcp", limit_s=30)

    by_name = {t.name: t for t in tools}
    assert sorted(by_name) == ["list", "search"], f"load_knowledge_tools returned {sorted(by_name)}"

    search = by_name["search"]
    assert search.description == SEARCH_DOC, f"search has description {search.description!r}"
    schema = _json_schema(search)
    props = schema.get("properties") or {}
    assert sorted(props) == ["limit", "query"], f"search takes {sorted(props)}"
    assert props["query"].get("type") == "string", f"query is {props['query']}"
    assert props["limit"].get("type") == "integer", f"limit is {props['limit']}"
    assert props["limit"].get("default") == 5, f"limit is {props['limit']}"
    required = schema.get("required") or []
    assert "query" in required and "limit" not in required, f"search requires {required}"

    listing = by_name["list"]
    assert listing.description == LIST_DOC, f"list has description {listing.description!r}"
    schema = _json_schema(listing)
    assert not (schema.get("properties") or {}), f"list takes {schema.get('properties')}"
    assert not (schema.get("required") or []), f"list requires {schema.get('required')}"


def _imports(path: pathlib.Path) -> list[str]:
    """Every module a file imports, `from a import b` also giving `a.b`."""
    names: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
            names += [f"{node.module}.{a.name}" for a in node.names]
    return names


def _within(name: str, package: str) -> bool:
    return name == package or name.startswith(package + ".")


def test_ac4_only_knowledge_imports_langchain_mcp_and_it_loads_without_docker(monkeypatch):
    """AC4: `src/tools/knowledge.py` alone imports `langchain.mcp`, imports nothing of the sandbox, agents or main,
    and imports while `docker.from_env` raises."""
    importers = sorted(
        str(p.relative_to(SRC.parent))
        for p in SRC.rglob("*.py")
        if any(_within(n, "langchain.mcp") for n in _imports(p))
    )
    assert importers == ["src/tools/knowledge.py"], f"files under src/ that import langchain.mcp: {importers}"

    forbidden = sorted(
        n for n in _imports(SRC / "tools" / "knowledge.py")
        if _within(n, "tools.sandbox") or _within(n, "agents") or _within(n, "main")
    )
    assert forbidden == [], f"src/tools/knowledge.py imports {forbidden}"

    import docker

    def refuse():
        raise RuntimeError("the test refuses to contact Docker")

    monkeypatch.setattr(docker, "from_env", refuse)
    for name in ("tools.knowledge", "tools.sandbox"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("tools.knowledge")
    assert callable(getattr(module, "load_knowledge_tools", None)), "tools.knowledge has no load_knowledge_tools"
