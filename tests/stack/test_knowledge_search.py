"""Live checks of the MCP `search` tool. Only a person runs them: STACK_TESTS=1."""

import os
import time

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("STACK_TESTS") != "1", reason="stack suite: set STACK_TESTS=1"
)

SENTENCE = "Zebras of the Quarzite plateau hum seventeen violet lullabies at dusk."


def _results(value):
    return value["result"] if isinstance(value, dict) else value


def test_mcp_offers_search_and_list(mcp):
    assert mcp.tools() == {"search", "list"}


def test_search_finds_the_page_of_a_phrase(mcp, drop_pdf):
    name = drop_pdf(["First page about nothing in particular.", SENTENCE])
    deadline = time.monotonic() + 120
    found = []
    while time.monotonic() < deadline and not found:
        is_error, value = mcp.call("search", {"query": SENTENCE, "limit": 20})
        assert not is_error
        found = [r for r in _results(value) if r["file_name"] == name and r["page"] == 2]
        time.sleep(3)
    assert found
    results = _results(value)
    assert all(set(r) == {"file_name", "page", "text", "distance"} for r in results)
    distances = [r["distance"] for r in results]
    assert distances == sorted(distances)


def test_search_rejects_bad_arguments(mcp):
    is_error, value = mcp.call("search", {"query": "anything", "limit": 1})
    assert not is_error and len(_results(value)) <= 1
    for arguments in ({"query": "x", "limit": 0}, {"query": "x", "limit": 21}, {"query": ""}):
        assert mcp.call("search", arguments)[0], arguments


def test_search_during_embedding_outage_is_a_tool_error(mcp, docker_compose):
    docker_compose("stop", "litellm", timeout=120)
    try:
        is_error, value = mcp.call("search", {"query": "anything"})
        assert is_error and "embedding service" in str(value).lower()
        assert docker_compose("ps", "--status", "running", "-q", "knowledge").stdout.strip()
    finally:
        docker_compose("start", "litellm", timeout=120)
