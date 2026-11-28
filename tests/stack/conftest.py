"""Fixtures of the stack suite. Run only by a person: STACK_TESTS=1.

Nothing here touches Docker at import or collection time. Secrets exist only
inside the test process and are never printed.
"""

import json
import subprocess
import time
import uuid
import urllib.error
import urllib.request

import pytest
from dotenv import dotenv_values

PROXY_URL = "http://127.0.0.1:4000"
PROJECT = "data-visualization-agent"
MCP_URL = "http://127.0.0.1:8765/mcp"


@pytest.fixture(scope="session")
def docker_compose(repo_root):
    def run(*args, timeout=60, env=None, check=False):
        return subprocess.run(
            ["docker", "compose", "-p", PROJECT, *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
            check=check,
        )

    return run


class _Secrets(dict):
    """The values of .env. The repr hides them, so a failure report never prints them."""

    def __repr__(self):
        return "<secrets hidden>"

    __str__ = __repr__


@pytest.fixture(scope="session")
def secrets(repo_root):
    return _Secrets(dotenv_values(repo_root / ".env"))


@pytest.fixture(scope="session")
def stack_up(docker_compose):
    result = docker_compose("up", "-d", "--build", timeout=15 * 60)
    started = result.returncode == 0
    assert started, "docker compose up -d failed"
    deadline = time.monotonic() + 300
    status = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{PROXY_URL}/health/readiness", timeout=5) as r:
                status = r.status
        except urllib.error.HTTPError as e:
            status = e.code
        except OSError:
            status = None
        if status == 200:
            return
        time.sleep(3)
    pytest.fail(f"readiness did not return 200 in time (last status {status})")


@pytest.fixture(scope="session")
def chat():
    def call(alias, bearer=None):
        headers = {"Content-Type": "application/json"}
        if bearer is not None:
            headers["Authorization"] = f"Bearer {bearer}"
        body = json.dumps({"model": alias, "messages": [{"role": "user", "content": "ping"}]})
        req = urllib.request.Request(
            f"{PROXY_URL}/v1/chat/completions", data=body.encode(), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                status, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            status, raw = e.code, e.read()
        try:
            parsed = json.loads(raw)
        except ValueError:
            parsed = {}
        return status, parsed if isinstance(parsed, dict) else {}

    return call


@pytest.fixture(scope="session")
def container_env_names(docker_compose):
    def names(service):
        ids = docker_compose("ps", "-q", service).stdout.split()
        assert ids, "no container for the service"
        out = subprocess.run(
            ["docker", "inspect", "--format", "{{range .Config.Env}}{{println .}}{{end}}", ids[0]],
            capture_output=True,
            text=True,
            timeout=60,
        ).stdout
        return {line.partition("=")[0] for line in out.splitlines() if line}

    return names


_INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-03-26",
        "capabilities": {},
        "clientInfo": {"name": "stack-test", "version": "0"},
    },
}
_BASE_HEADERS = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def _post(headers, body, timeout=30):
    """(status, response headers, text). No session; standard library only."""
    req = urllib.request.Request(
        MCP_URL, data=json.dumps(body).encode(), headers={**_BASE_HEADERS, **headers}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers, e.read().decode()


def _parse(text):
    """The JSON-RPC message of a JSON or text/event-stream body."""
    text = text.strip()
    if text.startswith("{"):
        return json.loads(text)
    for line in text.splitlines():
        if line.startswith("data:") and line[5:].strip():
            return json.loads(line[5:])
    return {}


@pytest.fixture(scope="session")
def mcp_post():
    def post(headers, body):
        return _post(headers, body)[0]

    return post


class McpSession:
    def __init__(self, session_id):
        self.headers = {"Mcp-Session-Id": session_id, "MCP-Protocol-Version": "2025-03-26"} if session_id else {}
        self._id = 1

    def _rpc(self, method, params=None):
        self._id += 1
        status, _, text = _post(self.headers, {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
        assert status == 200, f"{method} returned {status}"
        return _parse(text)

    def tools(self):
        return {t["name"] for t in self._rpc("tools/list").get("result", {}).get("tools", [])}

    def call(self, name, arguments):
        message = self._rpc("tools/call", {"name": name, "arguments": arguments})
        if "error" in message:
            return True, message["error"].get("message")
        result = message.get("result", {})
        content = result.get("structuredContent")
        if content is None:
            texts = [c.get("text", "") for c in result.get("content", [])]
            try:
                content = [json.loads(t) for t in texts] if len(texts) != 1 else json.loads(texts[0])
            except ValueError:
                content = texts
        return bool(result.get("isError")), content


@pytest.fixture(scope="session")
def mcp(stack_up):
    deadline = time.monotonic() + 180
    last = None
    while time.monotonic() < deadline:
        try:
            status, headers, text = _post({}, _INIT)
            if status == 200:
                session = McpSession(headers.get("Mcp-Session-Id"))
                _post(session.headers, {"jsonrpc": "2.0", "method": "notifications/initialized"})
                return session
            last = status
        except OSError as e:
            last = type(e).__name__
        time.sleep(3)
    pytest.fail(f"MCP initialize did not succeed in time (last: {last})")


def _build_pdf(lines):
    """A minimal PDF, one page per line of text; "" gives a page with no text."""
    n = len(lines)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * i} 0 R" for i in range(n))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {n} >>".encode())
    font = 3 + 2 * n
    for i, line in enumerate(lines):
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * i} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>".encode()
        )
        stream = f"BT /F1 12 Tf 72 700 Td ({line}) Tj ET".encode() if line else b""
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out = b"%PDF-1.4\n"
    offsets = []
    for i, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (i, obj)
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return out


@pytest.fixture
def drop_pdf(repo_root):
    written = []

    def drop(lines):
        name = f"stack-test-{uuid.uuid4().hex}.pdf"
        path = repo_root / "knowledge" / "pdfs" / name
        path.write_bytes(_build_pdf(lines))
        written.append(path)
        return name

    yield drop
    for path in written:
        path.unlink(missing_ok=True)
