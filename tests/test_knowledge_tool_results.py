"""Tests for item 003/03: a knowledge tool call returns plain text, and every failure comes back as an error result.

`src/` is put on `sys.path` here; coroutines run with `asyncio.run`. Success and
server errors go through the real `langchain.mcp.MCPAdapter` over a stand-in
`MCPServer` built like `knowledge/server.py`; the expected text is what the
unwrapped adapter tool gives for the same call, its text blocks joined by `\\n`
as they come. Other failures use a fake adapter whose `StructuredTool`s raise
or never return, with `CALL_TIMEOUT_S` shortened. Each test names its
criterion (ACn) or edge case (EDGE).
"""

import asyncio
import json
import pathlib
import sys

import pytest

SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import tools.knowledge as knowledge  # noqa: E402

from langchain.mcp import MCPAdapter as RealMCPAdapter  # noqa: E402
from langchain_core.messages import AIMessage, ToolMessage  # noqa: E402
from langchain_core.messages.content import create_image_block  # noqa: E402
from langchain_core.tools import StructuredTool  # noqa: E402
from langgraph.errors import GraphBubbleUp, GraphInterrupt  # noqa: E402
from langgraph.graph import END, START, MessagesState, StateGraph  # noqa: E402
from langgraph.prebuilt import ToolNode  # noqa: E402
from mcp.server.mcpserver import MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

URL = "http://127.0.0.1:8765/mcp"
EMBEDDING_ERROR = "The embedding service is unavailable (URLError); try again later"
SEARCH_ROWS = [
    {"file_name": "colour-guide.pdf", "page": 3, "text": "Use a sequential palette for ordered values.", "distance": 0.12},
    {"file_name": "charts.pdf", "page": 17, "text": "Start bar charts at zero.", "distance": 0.27},
    {"file_name": "charts.pdf", "page": 18, "text": "Label the axes.", "distance": 0.31},
    {"file_name": "charts.pdf", "page": 19, "text": "Avoid 3D effects.", "distance": 0.33},
    {"file_name": "charts.pdf", "page": 20, "text": "Sort bars by value.", "distance": 0.35},
    {"file_name": "charts.pdf", "page": 21, "text": "Prefer direct labels.", "distance": 0.38},
    {"file_name": "charts.pdf", "page": 22, "text": "Keep gridlines light.", "distance": 0.40},
]
LIST_ROW = {"file_name": "colour-guide.pdf", "pages": 12, "chunks": 30, "embedded_at": "2026-01-01T00:00:00+00:00"}
SEARCH_SCHEMA = {
    "type": "object",
    "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 5}},
    "required": ["query"],
}
LIST_SCHEMA = {"type": "object", "properties": {}}


def _fixed_sentence(type_name: str) -> str:
    return f"The knowledge server did not answer ({type_name}). Continue without it."


def _stand_in(search_rows=(), list_rows=(), embedding_down=False) -> MCPServer:
    """An `MCPServer` built like `knowledge/server.py`, answering from the given rows."""
    server = MCPServer("knowledge")

    @server.tool(name="list")
    def list_documents() -> list[dict]:
        """List the embedded PDFs: file name, pages, chunks and embedding time."""
        return [dict(r) for r in list_rows]

    @server.tool(name="search")
    def search(query: str, limit: int = 5) -> list[dict]:
        """Closest PDF chunks to a phrase, closest first: file name, 1-based page, text and cosine distance."""
        if not query.strip():
            raise ToolError("query must not be empty")
        if not 1 <= limit <= 20:
            raise ToolError("limit must be between 1 and 20")
        if embedding_down:
            raise ToolError(EMBEDDING_ERROR)
        return [dict(r) for r in search_rows][:limit]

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


def _fake_tools(coroutine) -> _Recorder:
    """A fake adapter listing `search` and `list` as `StructuredTool`s that run `coroutine`."""

    async def list_tools():
        return [
            StructuredTool(
                name=name,
                description=f"fake {name}",
                args_schema=schema,
                coroutine=coroutine,
                response_format="content_and_artifact",
            )
            for name, schema in (("search", SEARCH_SCHEMA), ("list", LIST_SCHEMA))
        ]

    return _Recorder(list_tools)


def _raising(exc: BaseException):
    async def call(**_):
        raise exc

    return call


async def _never_return(**_):
    await asyncio.Event().wait()


def _call(name: str, args: dict, call_id: str = "call-1") -> dict:
    return {"type": "tool_call", "name": name, "args": args, "id": call_id}


def _run(make_coro, row: str, limit_s: float = 30):
    """Run `make_coro()` under `asyncio.run`; fail (naming the row) if it does not end within `limit_s`."""

    async def run():
        task = asyncio.ensure_future(make_coro())
        done, _ = await asyncio.wait({task}, timeout=limit_s)
        if not done:
            task.cancel()
            pytest.fail(f"[{row}] the call did not end within {limit_s} s")
        return task.result()

    return asyncio.run(run())


async def _loaded() -> dict:
    tools = await knowledge.load_knowledge_tools(URL)
    by_name = {t.name: t for t in tools}
    assert sorted(by_name) == ["list", "search"], f"load_knowledge_tools returned {sorted(by_name)}"
    return by_name


async def _raw_text(server: MCPServer, name: str, args: dict) -> str:
    """The text blocks of the unwrapped adapter tool's answer, joined by `\\n` as they come."""
    raw = {t.name: t for t in await RealMCPAdapter(server).list_tools()}
    message = await raw[name].ainvoke(_call(name, args))
    blocks = message.content if isinstance(message.content, list) else [{"type": "text", "text": message.content}]
    return "\n".join(b["text"] for b in blocks if isinstance(b, dict) and b.get("type") == "text")


def _json_objects(text: str) -> list[dict]:
    """Every JSON object that can be read from `text`, wherever it starts (not one per line)."""
    decoder = json.JSONDecoder()
    found, i = [], 0
    while (i := text.find("{", i)) != -1:
        try:
            obj, end = decoder.raw_decode(text, i)
        except json.JSONDecodeError:
            i += 1
            continue
        if isinstance(obj, dict):
            found.append(obj)
        i = end
    return found


def _assert_message(message, row: str, status: str) -> str:
    assert isinstance(message, ToolMessage), f"[{row}] the call returned {type(message).__name__}, not a ToolMessage"
    assert isinstance(message.content, str), f"[{row}] content is {type(message.content).__name__}: {message.content!r}"
    assert message.status == status, f"[{row}] status is {message.status!r}: {message.content!r}"
    return message.content


# (row id, server rows for search, server rows for list, tool, args, expected rows or None for `No results.`)
AC1_ROWS = [
    ("search-two-rows", SEARCH_ROWS[:2], [], "search", {"query": "colour of bars"}, SEARCH_ROWS[:2]),
    ("list-one-pdf", [], [LIST_ROW], "list", {}, [LIST_ROW]),
    ("search-no-rows", [], [], "search", {"query": "colour of bars"}, None),
    ("list-no-pdf", [], [], "list", {}, None),
]


@pytest.mark.parametrize(("row", "search_rows", "list_rows", "name", "args", "rows"), AC1_ROWS, ids=[r[0] for r in AC1_ROWS])
def test_ac1_answering_server_gives_success_and_the_text_blocks_joined(row, search_rows, list_rows, name, args, rows, monkeypatch):
    """AC1 (+ edge cases: content is never a list; blocks joined as they come, not re-serialised)."""
    server = _stand_in(search_rows, list_rows)
    monkeypatch.setattr(knowledge, "MCPAdapter", _serving(server))

    async def go():
        tools = await _loaded()
        return await tools[name].ainvoke(_call(name, args)), await _raw_text(server, name, args)

    message, raw = _run(go, row)

    content = _assert_message(message, row, "success")
    if rows is None:
        assert content == "No results.", f"[{row}] content is {content!r}"
        return
    assert content == raw, f"[{row}] content is not the server's text blocks joined by newlines: {content!r}"
    objects = _json_objects(content)
    assert objects == rows, f"[{row}] JSON objects read from the content: {objects}"
    if name == "search":
        for obj in objects:
            assert sorted(obj) == ["distance", "file_name", "page", "text"], f"[{row}] a row has {sorted(obj)}"
    else:
        assert LIST_ROW["file_name"] in content, f"[{row}] content does not hold {LIST_ROW['file_name']!r}"


# (row id, stand-in options, args, text the server's message holds)
AC2_ROWS = [
    ("empty-query", {}, {"query": ""}, "query must not be empty"),
    ("limit-0", {}, {"query": "colour of bars", "limit": 0}, "limit must be between 1 and 20"),
    ("embedding-outage", {"embedding_down": True}, {"query": "colour of bars"}, "embedding service"),
]


@pytest.mark.parametrize(("row", "options", "args", "holds"), AC2_ROWS, ids=[r[0] for r in AC2_ROWS])
def test_ac2_server_error_gives_error_status_and_the_servers_own_text(row, options, args, holds, monkeypatch):
    """AC2: `isError=True` gives `status` `error` and the server's own text as a `str`; nothing is raised."""
    server = _stand_in(SEARCH_ROWS, [LIST_ROW], **options)
    monkeypatch.setattr(knowledge, "MCPAdapter", _serving(server))

    async def go():
        tools = await _loaded()
        try:
            message = await tools["search"].ainvoke(_call("search", args))
        except Exception as e:
            pytest.fail(f"[{row}] the call raised {e!r}")
        return message, await _raw_text(server, "search", args)

    message, raw = _run(go, row)

    content = _assert_message(message, row, "error")
    assert content == raw, f"[{row}] content {content!r} is not the server's text {raw!r}"
    assert holds in content, f"[{row}] content {content!r} does not hold {holds!r}"


# (row id, the fake call, `<exception type>`)
AC3_ROWS = [
    ("call-raises-ConnectionError", _raising(ConnectionError("connection refused")), "ConnectionError"),
    ("no-answer-within-CALL_TIMEOUT_S", _never_return, "TimeoutError"),
]


@pytest.mark.parametrize(("row", "coroutine", "type_name"), AC3_ROWS, ids=[r[0] for r in AC3_ROWS])
def test_ac3_other_failure_gives_error_status_and_the_fixed_sentence(row, coroutine, type_name, monkeypatch):
    """AC3: any other failure, or no answer within the shortened `CALL_TIMEOUT_S`, gives the fixed sentence."""
    monkeypatch.setattr(knowledge, "MCPAdapter", _fake_tools(coroutine))
    monkeypatch.setattr(knowledge, "CALL_TIMEOUT_S", 0.5, raising=False)

    async def go():
        tools = await _loaded()
        try:
            return await tools["search"].ainvoke(_call("search", {"query": "colour of bars"}))
        except Exception as e:
            pytest.fail(f"[{row}] the call raised {e!r}")

    message = _run(go, row, limit_s=10)

    content = _assert_message(message, row, "error")
    assert content == _fixed_sentence(type_name), f"[{row}] content is {content!r}"


AC4_ROWS = [
    ("GraphBubbleUp", GraphBubbleUp()),
    ("GraphInterrupt", GraphInterrupt(())),
]


@pytest.mark.parametrize(("row", "bubble"), AC4_ROWS, ids=[r[0] for r in AC4_ROWS])
def test_ac4_graph_bubble_up_reaches_the_caller_unchanged(row, bubble, monkeypatch):
    """AC4: a `GraphBubbleUp` raised inside a call is the very exception the caller gets.

    The same tool first fails with a `RuntimeError`, which must come back as an error
    result: that proves the call is guarded, so the pass-through is a real exception to it.
    """
    raised: list[BaseException] = [RuntimeError("boom")]

    async def call(**_):
        raise raised.pop(0)

    monkeypatch.setattr(knowledge, "MCPAdapter", _fake_tools(call))
    raised.append(bubble)

    async def go():
        tools = await _loaded()
        try:
            guarded = await tools["search"].ainvoke(_call("search", {"query": "x"}, "call-1"))
        except Exception as e:
            pytest.fail(f"[{row}] a RuntimeError in the call was raised to the caller: {e!r}")
        try:
            await tools["search"].ainvoke(_call("search", {"query": "x"}, "call-2"))
        except GraphBubbleUp as e:
            return guarded, e
        pytest.fail(f"[{row}] the {row} raised inside the call did not reach the caller")

    guarded, caught = _run(go, row, limit_s=10)

    assert _assert_message(guarded, row, "error") == _fixed_sentence("RuntimeError"), f"[{row}] {guarded.content!r}"
    assert caught is bubble, f"[{row}] the caller got {caught!r}, not the exception raised inside the call"


def _graph(tools):
    builder = StateGraph(MessagesState)
    builder.add_node("tools", ToolNode(tools))  # default error handling: no handle_tool_errors
    builder.add_edge(START, "tools")
    builder.add_edge("tools", END)
    return builder.compile()


# (row id, adapter factory, search args, expected status)
AC5_ROWS = [
    ("search-succeeds", lambda: _serving(_stand_in(SEARCH_ROWS[:2], [LIST_ROW])), {"query": "colour of bars"}, "success"),
    ("server-answers-with-error", lambda: _serving(_stand_in(SEARCH_ROWS, [LIST_ROW])), {"query": ""}, "error"),
    ("call-raises-ConnectionError", lambda: _fake_tools(_raising(ConnectionError("refused"))), {"query": "x"}, "error"),
]


@pytest.mark.parametrize(("row", "factory", "args", "status"), AC5_ROWS, ids=[r[0] for r in AC5_ROWS])
def test_ac5_default_tool_node_answers_the_search_call_and_does_not_raise(row, factory, args, status, monkeypatch):
    """AC5 (+ edge case: the tool node is built without `handle_tool_errors`)."""
    monkeypatch.setattr(knowledge, "MCPAdapter", factory())
    ai = AIMessage(content="", tool_calls=[{"name": "search", "args": args, "id": "call-1"}])

    async def go():
        tools = await _loaded()
        try:
            return await _graph(list(tools.values())).ainvoke({"messages": [ai]})
        except Exception as e:
            pytest.fail(f"[{row}] the run raised {e!r}")

    result = _run(go, row)

    answers = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert len(answers) == 1, f"[{row}] the run added {len(answers)} tool messages: {result['messages']}"
    assert answers[0].tool_call_id == "call-1", f"[{row}] the tool message answers {answers[0].tool_call_id!r}"
    content = _assert_message(answers[0], row, status)
    if row == "search-succeeds":
        assert _json_objects(content) == SEARCH_ROWS[:2], f"[{row}] content is {content!r}"
    elif row == "server-answers-with-error":
        assert "query must not be empty" in content, f"[{row}] content is {content!r}"
        assert content != _fixed_sentence("ToolException"), f"[{row}] the server's text was replaced: {content!r}"
    else:
        assert content == _fixed_sentence("ConnectionError"), f"[{row}] content is {content!r}"


def test_edge_two_calls_after_one_load_both_answer_without_new_discovery(monkeypatch):
    """EDGE: two calls after one `load_knowledge_tools` both answer; discovery does not run again; nothing left open."""
    recorder = _serving(_stand_in(SEARCH_ROWS[:2], [LIST_ROW]))
    monkeypatch.setattr(knowledge, "MCPAdapter", recorder)

    async def go():
        before = asyncio.all_tasks()
        tools = await _loaded()
        first = await tools["search"].ainvoke(_call("search", {"query": "colour"}, "call-1"))
        second = await tools["search"].ainvoke(_call("search", {"query": "bars"}, "call-2"))
        await asyncio.sleep(0)
        left = [t for t in asyncio.all_tasks() - before if not t.done()]
        return first, second, left

    first, second, left = _run(go, "two-calls")

    for row, message in (("first", first), ("second", second)):
        assert _json_objects(_assert_message(message, row, "success")) == SEARCH_ROWS[:2], f"[{row}] {message.content!r}"
    assert recorder.urls == [URL] and recorder.list_calls == 1, f"discovery ran {recorder.list_calls} times"
    assert left == [], f"tasks outlived the calls: {left}"


def test_edge_list_and_search_at_the_same_time_both_answer(monkeypatch):
    """EDGE: `list` and `search` called together with `asyncio.gather` both answer."""
    monkeypatch.setattr(knowledge, "MCPAdapter", _serving(_stand_in(SEARCH_ROWS[:2], [LIST_ROW])))

    async def go():
        tools = await _loaded()
        return await asyncio.gather(
            tools["list"].ainvoke(_call("list", {}, "call-1")),
            tools["search"].ainvoke(_call("search", {"query": "colour"}, "call-2")),
        )

    listed, searched = _run(go, "gather")

    assert _json_objects(_assert_message(listed, "list", "success")) == [LIST_ROW], f"[list] {listed.content!r}"
    assert _json_objects(_assert_message(searched, "search", "success")) == SEARCH_ROWS[:2], f"[search] {searched.content!r}"


def test_edge_search_without_limit_gets_the_servers_default_of_five(monkeypatch):
    """EDGE: `search` without `limit` reaches the server without one, so its default of 5 applies."""
    monkeypatch.setattr(knowledge, "MCPAdapter", _serving(_stand_in(SEARCH_ROWS, [LIST_ROW])))

    async def go():
        return await (await _loaded())["search"].ainvoke(_call("search", {"query": "colour"}))

    message = _run(go, "no-limit")

    objects = _json_objects(_assert_message(message, "no-limit", "success"))
    assert objects == SEARCH_ROWS[:5], f"[no-limit] the server answered {len(objects)} rows: {message.content!r}"


def test_edge_a_result_without_text_blocks_gives_no_results(monkeypatch):
    """EDGE: a result whose only block is not text gives `No results.`."""

    async def image_only(**_):
        return [create_image_block(base64="iVBORw0KGgo=", mime_type="image/png")], None

    monkeypatch.setattr(knowledge, "MCPAdapter", _fake_tools(image_only))

    async def go():
        return await (await _loaded())["list"].ainvoke(_call("list", {}))

    message = _run(go, "image-only")

    assert _assert_message(message, "image-only", "success") == "No results.", f"[image-only] {message.content!r}"
