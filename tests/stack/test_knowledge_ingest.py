"""Live checks of PDF ingestion and the MCP `list` tool. Only a person runs them: STACK_TESTS=1."""

import os
import subprocess
import time
from datetime import datetime

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("STACK_TESTS") != "1", reason="stack suite: set STACK_TESTS=1"
)

LONG = "The quick brown fox jumps over the lazy dog. " * 40  # about 1,800 characters: two chunks


def _psql(docker_compose, sql):
    return docker_compose(
        "exec", "-T", "vectordb", "psql", "-U", "knowledge", "-d", "knowledge", "-tAc", sql
    ).stdout.strip()


def _new_session():
    """A fresh MCP session; the server forgets sessions when it restarts."""
    from conftest import _INIT, McpSession, _post

    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        try:
            status, headers, _ = _post({}, _INIT)
            if status == 200:
                session = McpSession(headers.get("Mcp-Session-Id"))
                _post(session.headers, {"jsonrpc": "2.0", "method": "notifications/initialized"})
                return session
        except OSError:
            pass
        time.sleep(3)
    pytest.fail("MCP initialize did not succeed in time")


@pytest.fixture
def mcp(stack_up):
    return _new_session()


def _entry(mcp, name):
    is_error, listing = mcp.call("list", {})
    assert not is_error
    if isinstance(listing, dict):  # a list[dict] tool comes back as {"result": [...]}
        listing = listing["result"]
    return next((e for e in listing if e["file_name"] == name), None)


def _wait(predicate, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(3)
    return None


def _running(docker_compose):
    return bool(docker_compose("ps", "--status", "running", "-q", "knowledge").stdout.strip())


def _log(docker_compose):
    return docker_compose("logs", "--no-log-prefix", "knowledge").stdout


def test_copied_pdf_appears_in_list(mcp, drop_pdf):
    name = drop_pdf([LONG, "second page"])
    entry = _wait(lambda: _entry(mcp, name), 120)
    assert entry is not None
    assert entry["pages"] == 2 and entry["chunks"] >= 2
    datetime.fromisoformat(entry["embedded_at"])


def test_changed_pdf_is_embedded_again(mcp, drop_pdf, repo_root):
    name = drop_pdf([LONG, "second page"])
    first = _wait(lambda: _entry(mcp, name), 120)
    assert first is not None
    from conftest import _build_pdf

    (repo_root / "knowledge" / "pdfs" / name).write_bytes(_build_pdf([LONG, "second page", "third page"]))
    second = _wait(lambda: (e := _entry(mcp, name)) and e["pages"] == 3 and e, 120)
    assert second
    assert datetime.fromisoformat(second["embedded_at"]) > datetime.fromisoformat(first["embedded_at"])


def test_deleted_pdf_leaves_list_and_database(mcp, drop_pdf, docker_compose, repo_root):
    name = drop_pdf(["some text"])
    assert _wait(lambda: _entry(mcp, name), 120)
    (repo_root / "knowledge" / "pdfs" / name).unlink()
    assert _wait(lambda: _entry(mcp, name) is None, 60)
    assert _psql(docker_compose, f"select count(*) from documents where file_name = '{name}'") == "0"
    assert _psql(docker_compose, "select count(*) from chunks where document_id not in (select id from documents)") == "0"


def test_pdf_without_text_is_skipped(mcp, drop_pdf, docker_compose):
    name = drop_pdf(["", ""])
    time.sleep(30)
    assert _entry(mcp, name) is None
    assert _running(docker_compose)
    assert sum(1 for line in _log(docker_compose).splitlines() if line.startswith(f"skipped {name}")) == 1


def test_restart_keeps_chunk_count(mcp, drop_pdf, docker_compose):
    name = drop_pdf([LONG, "second page"])
    before = _wait(lambda: _entry(mcp, name), 120)
    assert before is not None
    rows = f"select count(*) from chunks c join documents d on d.id = c.document_id where d.file_name = '{name}'"
    count = _psql(docker_compose, rows)
    assert docker_compose("restart", timeout=300).returncode == 0
    time.sleep(30)
    mcp = _new_session()
    after = _wait(lambda: _entry(mcp, name), 120)
    assert after is not None and after["chunks"] == before["chunks"]
    assert _psql(docker_compose, rows) == count


def test_embedding_outage_is_retried(mcp, drop_pdf, docker_compose):
    docker_compose("stop", "litellm", timeout=120)
    try:
        name = drop_pdf(["some text"])
        time.sleep(30)
        assert _entry(mcp, name) is None
        assert _running(docker_compose)
        assert f"failed {name}" in _log(docker_compose)
    finally:
        docker_compose("start", "litellm", timeout=120)
    assert _wait(lambda: _entry(mcp, name), 120)
