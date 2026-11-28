"""Live checks of PDF ingestion and the MCP `list` tool. Only a person runs them: STACK_TESTS=1."""

import os
import subprocess
import time
from datetime import datetime

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("STACK_TESTS") != "1", reason="stack suite: set STACK_TESTS=1"
)

TEXT = ["First page of the stack test document. " * 3, "Second page of the stack test document. " * 3]


def _psql(docker_compose, sql):
    return docker_compose(
        "exec", "-T", "vectordb", "psql", "-U", "knowledge", "-d", "knowledge", "-tAc", sql
    ).stdout.strip()


def _entry(mcp, name):
    is_error, items = mcp.call("list", {})
    assert not is_error
    if isinstance(items, dict):
        items = items.get("result", [])
    return next((i for i in items if i["file_name"] == name), None)


def _wait_listed(mcp, name, seconds, present=True):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        entry = _entry(mcp, name)
        if (entry is not None) == present:
            return entry
        time.sleep(3)
    return _entry(mcp, name)


def _logs(docker_compose):
    return docker_compose("logs", "--no-color", "knowledge").stdout


def _running(docker_compose):
    return "running" in docker_compose("ps", "--status", "running", "knowledge").stdout


def test_copied_pdf_appears_in_list(mcp, drop_pdf):
    name = drop_pdf(TEXT)
    entry = _wait_listed(mcp, name, 120)
    assert entry is not None
    assert entry["pages"] == 2 and entry["chunks"] >= 2
    datetime.fromisoformat(entry["embedded_at"])


def test_changed_pdf_is_embedded_again(mcp, drop_pdf, repo_root):
    name = drop_pdf(TEXT)
    first = _wait_listed(mcp, name, 120)
    assert first is not None
    other = drop_pdf(TEXT + ["Third page of the stack test document. " * 3])
    path = repo_root / "knowledge" / "pdfs"
    (path / name).write_bytes((path / other).read_bytes())
    (path / other).unlink()
    deadline = time.monotonic() + 120
    entry = first
    while time.monotonic() < deadline and entry["pages"] != 3:
        time.sleep(3)
        entry = _entry(mcp, name) or entry
    assert entry["pages"] == 3
    assert datetime.fromisoformat(entry["embedded_at"]) > datetime.fromisoformat(first["embedded_at"])


def test_deleted_pdf_leaves_list_and_database(mcp, drop_pdf, docker_compose, repo_root):
    name = drop_pdf(TEXT)
    assert _wait_listed(mcp, name, 120) is not None
    (repo_root / "knowledge" / "pdfs" / name).unlink()
    assert _wait_listed(mcp, name, 60, present=False) is None
    assert _psql(docker_compose, f"select count(*) from documents where file_name = '{name}'") == "0"
    assert _psql(docker_compose, "select count(*) from chunks where document_id not in (select id from documents)") == "0"


def test_pdf_without_text_is_skipped(mcp, drop_pdf, docker_compose):
    name = drop_pdf(["", ""])
    time.sleep(30)
    assert _entry(mcp, name) is None
    assert _running(docker_compose)
    assert _logs(docker_compose).count(f"skipped {name}") == 1


def test_restart_keeps_chunk_count(mcp, drop_pdf, docker_compose):
    name = drop_pdf(TEXT)
    before = _wait_listed(mcp, name, 120)
    assert before is not None
    count_sql = f"select count(*) from chunks c join documents d on d.id = c.document_id where d.file_name = '{name}'"
    rows = _psql(docker_compose, count_sql)
    docker_compose("restart", timeout=300)
    time.sleep(30)
    deadline = time.monotonic() + 180
    after = None
    while time.monotonic() < deadline and after is None:
        try:
            after = _entry(mcp, name)
        except Exception:
            time.sleep(3)
    assert after is not None and after["chunks"] == before["chunks"]
    assert _psql(docker_compose, count_sql) == rows


def test_embedding_outage_is_retried(mcp, drop_pdf, docker_compose):
    docker_compose("stop", "litellm", timeout=120)
    try:
        name = drop_pdf(TEXT)
        time.sleep(30)
        assert _entry(mcp, name) is None
        assert _running(docker_compose)
        assert f"failed {name}" in _logs(docker_compose)
    finally:
        docker_compose("start", "litellm", timeout=120)
    assert _wait_listed(mcp, name, 120) is not None
