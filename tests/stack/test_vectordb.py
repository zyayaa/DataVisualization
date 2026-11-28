"""Live checks of the vectordb service and the embedding alias. Only a person runs them: STACK_TESTS=1."""

import json
import os
import subprocess
import urllib.request

import pytest

from conftest import PROJECT, PROXY_URL

pytestmark = pytest.mark.skipif(
    os.environ.get("STACK_TESTS") != "1", reason="stack suite: set STACK_TESTS=1"
)


def _container(docker_compose, service):
    ids = docker_compose("ps", "-q", service).stdout.split()
    assert ids, f"no container for {service}"
    return ids[0]


def _inspect(container, fmt):
    return subprocess.run(
        ["docker", "inspect", "--format", fmt, container],
        capture_output=True, text=True, timeout=60,
    ).stdout.strip()


def test_vectordb_is_healthy(stack_up, docker_compose):
    assert _inspect(_container(docker_compose, "vectordb"), "{{.State.Health.Status}}") == "healthy"


def test_vector_extension_is_available(stack_up, docker_compose):
    out = docker_compose(
        "exec", "-T", "vectordb", "psql", "-U", "knowledge", "-d", "knowledge", "-tAc",
        "select name from pg_available_extensions where name = 'vector'",
    ).stdout
    assert out.strip() == "vector"


def test_vectordb_publishes_no_port(stack_up, docker_compose):
    assert _inspect(_container(docker_compose, "vectordb"), "{{json .NetworkSettings.Ports}}") in (
        "{}", '{"5432/tcp":null}',
    )


def test_databases_use_separate_volumes(stack_up, docker_compose):
    fmt = "{{range .Mounts}}{{.Name}} {{end}}"
    assert f"{PROJECT}_litellm_pgdata" in _inspect(_container(docker_compose, "db"), fmt).split()
    assert f"{PROJECT}_knowledge_pgdata" in _inspect(_container(docker_compose, "vectordb"), fmt).split()


def test_sandbox_cannot_reach_vectordb(stack_up, docker_compose):
    code = (
        "import socket,sys\n"
        "try:\n socket.create_connection(('vectordb',5432),timeout=5)\n"
        "except OSError:\n sys.exit(0)\n"
        "sys.exit(1)\n"
    )
    assert docker_compose("exec", "-T", "sandbox", "python", "-c", code).returncode == 0


def test_proxy_embeds_with_768_values(stack_up, secrets):
    req = urllib.request.Request(
        f"{PROXY_URL}/v1/embeddings",
        data=json.dumps({"model": "nomic-embed-text", "input": "search_document: hello"}).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {secrets['LITELLM_MASTER_KEY']}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        status, body = r.status, json.loads(r.read())
    assert status == 200
    assert len(body["data"]) == 1 and len(body["data"][0]["embedding"]) == 768
