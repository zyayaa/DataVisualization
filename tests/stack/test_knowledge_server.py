"""Live checks of the knowledge service's server and its loopback boundary. Only a person runs them: STACK_TESTS=1."""

import json
import os
import socket
import subprocess

import pytest

from conftest import MCP_URL, _INIT

pytestmark = pytest.mark.skipif(
    os.environ.get("STACK_TESTS") != "1", reason="stack suite: set STACK_TESTS=1"
)


def _container(docker_compose):
    ids = docker_compose("ps", "-q", "knowledge").stdout.split()
    assert ids, "no container for knowledge"
    return ids[0]


def _psql(docker_compose, sql):
    return docker_compose(
        "exec", "-T", "vectordb", "psql", "-U", "knowledge", "-d", "knowledge", "-tAc", sql
    ).stdout.strip()


def test_knowledge_is_running(stack_up, docker_compose):
    out = subprocess.run(
        ["docker", "inspect", "--format", "{{.State.Running}}", _container(docker_compose)],
        capture_output=True, text=True, timeout=60,
    ).stdout.strip()
    assert out == "true"


def test_schema_exists(mcp, docker_compose):
    assert _psql(docker_compose, "select count(*) from information_schema.tables where table_name in ('documents','chunks')") == "2"
    assert _psql(docker_compose, "select format_type(atttypid, atttypmod) from pg_attribute where attrelid = 'chunks'::regclass and attname = 'embedding'") == "vector(768)"
    assert _psql(docker_compose, "select am.amname from pg_class c join pg_am am on am.oid = c.relam where c.relname = 'chunks_embedding_hnsw'") == "hnsw"


def test_mcp_initialize_succeeds_on_loopback(mcp):
    assert mcp is not None


def test_foreign_host_gets_421(mcp, mcp_post):
    for host in ("evil.example:8765", "knowledge:8765"):
        assert mcp_post({"Host": host}, _INIT) == 421, host


def test_foreign_origin_gets_403(mcp, mcp_post):
    assert mcp_post({"Host": "127.0.0.1:8765", "Origin": "http://evil.example"}, _INIT) == 403


def test_loopback_origin_is_not_refused(mcp, mcp_post):
    assert mcp_post({"Origin": "http://localhost:3000"}, _INIT) not in (403, 421)


def test_mcp_port_is_loopback_only(stack_up, docker_compose):
    out = subprocess.run(
        ["docker", "inspect", "--format", "{{json .NetworkSettings.Ports}}", _container(docker_compose)],
        capture_output=True, text=True, timeout=60,
    ).stdout
    bindings = json.loads(out).get("8765/tcp") or []
    assert bindings and {b["HostIp"] for b in bindings} == {"127.0.0.1"}


def _lan_ip():
    for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        if not info[4][0].startswith("127."):
            return info[4][0]
    try:  # no route is sent; this only picks the outgoing interface
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        return None if ip.startswith("127.") else ip
    except OSError:
        return None


def test_lan_address_is_refused(stack_up):
    ip = _lan_ip()
    if ip is None:
        pytest.skip("the host has no non-loopback IPv4 address")
    with pytest.raises(OSError):
        socket.create_connection((ip, 8765), timeout=5).close()
