"""Tests for item 003/01: the root environment gets the MCP client of `langchain`.

AC1 and AC2 read the root `pyproject.toml` and `uv.lock` with `tomllib` and
`packaging`. AC3 runs the real `langchain.mcp.MCPAdapter` against a stand-in
`MCPServer` built here, in-process, and records every outbound connection.
Each test names its criterion (ACn); edge cases are folded into the test of
the criterion they belong to.
"""

import asyncio
import ipaddress
import socket

import tomllib
from packaging.requirements import Requirement
from packaging.version import Version

# Direct dependencies already locked for Python 3.15 that `langchain[mcp]==1.5.2`
# resolves with unchanged (brief, External facts); `uv lock` without `--upgrade` keeps them.
KEPT_VERSIONS = {
    "langchain": "1.5.2",
    "langchain-core": "1.8.5",
    "langchain-openai": "1.8.5",
    "langgraph": "1.2.24",
}
STAND_IN_TEXT = "stand-in knowledge server says hello"


def _toml(repo_root, relative) -> dict:
    path = repo_root / relative
    assert path.is_file(), f"{relative} does not exist"
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _requirements(entries) -> list[Requirement]:
    return [Requirement(str(e)) for e in entries or [] if isinstance(e, str)]


def _all_root_requirements(project_file) -> list[Requirement]:
    project = project_file.get("project") or {}
    reqs = _requirements(project.get("dependencies"))
    for group in (project.get("optional-dependencies") or {}).values():
        reqs += _requirements(group)
    for group in (project_file.get("dependency-groups") or {}).values():
        reqs += _requirements(group)
    return reqs


def _locked(lock, name) -> list[dict]:
    return [p for p in lock.get("package", []) if isinstance(p, dict) and p.get("name") == name]


def test_ac1_pyproject_declares_python_3_15_and_langchain_mcp_extra(repo_root):
    """AC1 (+ edge case: the `dev` group keeps `types-docker`)."""
    data = _toml(repo_root, "pyproject.toml")
    project = data.get("project") or {}
    assert project.get("requires-python") == ">=3.15", f"requires-python is {project.get('requires-python')!r}"

    deps = _requirements(project.get("dependencies"))
    langchain = [r for r in deps if r.name.lower() == "langchain"]
    assert len(langchain) == 1, f"[project].dependencies name langchain {len(langchain)} times"
    req = langchain[0]
    assert "mcp" in req.extras, f"langchain is required with extras {sorted(req.extras)}, not mcp"
    assert req.specifier.contains("1.5.2"), f"the constraint {req.specifier!s} refuses langchain 1.5.2"
    assert not req.specifier.contains("1.5.1"), f"the constraint {req.specifier!s} admits langchain 1.5.1"

    service = {r.name.lower() for r in _requirements((_toml(repo_root, "knowledge/pyproject.toml").get("project") or {}).get("dependencies"))}
    forbidden = service | {"mcp", "fastmcp", "psycopg", "psycopg-binary", "pypdf"}
    named = sorted({r.name.lower() for r in _all_root_requirements(data)} & forbidden)
    assert named == [], f"the root pyproject.toml names {named}"

    dev = [r.name.lower() for r in _requirements((data.get("dependency-groups") or {}).get("dev"))]
    assert "types-docker" in dev, "the dev dependency group no longer holds types-docker"


def test_ac2_lock_resolved_for_3_15_with_langchain_mcp(repo_root):
    """AC2 (+ edge case: versions already locked for Python 3.15 stay)."""
    project_name = (_toml(repo_root, "pyproject.toml").get("project") or {}).get("name")
    lock = _toml(repo_root, "uv.lock")
    assert lock.get("requires-python") == ">=3.15", f"uv.lock is resolved for {lock.get('requires-python')!r}"

    langchain = _locked(lock, "langchain")
    assert len(langchain) == 1, f"uv.lock holds {len(langchain)} langchain entries"
    assert Version(langchain[0]["version"]) >= Version("1.5.2"), f"langchain is locked at {langchain[0]['version']}"

    roots = [p for p in lock.get("package", []) if p.get("name") == project_name]
    assert len(roots) == 1, "uv.lock holds no single root package"
    root_langchain = [d for d in roots[0].get("dependencies") or [] if d.get("name") == "langchain"]
    assert any("mcp" in (d.get("extra") or []) for d in root_langchain), "the locked root package does not take langchain[mcp]"

    assert len(_locked(lock, "fastmcp")) == 1, "uv.lock does not lock fastmcp exactly once"
    mcp = _locked(lock, "mcp")
    assert len(mcp) == 1, f"uv.lock holds {len(mcp)} mcp entries"
    assert Version(mcp[0]["version"]).major == 2, f"mcp is locked at {mcp[0]['version']}, not 2.x"

    for name, version in KEPT_VERSIONS.items():
        locked = [p.get("version") for p in _locked(lock, name)]
        assert locked == [version], f"{name} is locked at {locked}, not kept at {version}"


def _is_loopback(host) -> bool:
    if host in ("localhost", "", None):
        return True
    try:
        return ipaddress.ip_address(str(host).split("%")[0]).is_loopback
    except ValueError:
        return False


def test_ac3_real_mcp_adapter_lists_and_calls_a_stand_in_tool(monkeypatch):
    """AC3: the real `MCPAdapter` lists the stand-in's tool, the call returns its text, nothing outside loopback is contacted."""
    contacted: list[str] = []
    real_connect, real_connect_ex, real_getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def _guard(address):
        host = address[0] if isinstance(address, tuple) else None
        if isinstance(address, tuple) and not _is_loopback(host):
            contacted.append(str(address))
            raise OSError(f"test refuses non-loopback connection to {address}")

    def connect(self, address):
        _guard(address)
        return real_connect(self, address)

    def connect_ex(self, address):
        _guard(address)
        return real_connect_ex(self, address)

    def getaddrinfo(host, *args, **kwargs):
        if not _is_loopback(host):
            contacted.append(f"getaddrinfo {host}")
            raise OSError(f"test refuses to resolve {host}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)

    from langchain.mcp import MCPAdapter
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("stand-in")

    @server.tool(name="greet")
    def greet(name: str) -> str:
        """Greet someone."""
        return f"{STAND_IN_TEXT}, {name}"

    async def run():
        tools = await MCPAdapter(server).list_tools()
        names = [t.name for t in tools]
        assert names == ["greet"], f"the adapter listed {names}"
        message = await tools[0].ainvoke({"type": "tool_call", "name": "greet", "args": {"name": "ana"}, "id": "call-1"})
        return message

    message = asyncio.run(run())
    content = message.content
    text = content if isinstance(content, str) else "\n".join(
        b if isinstance(b, str) else str(b.get("text", "")) for b in content
    )
    assert getattr(message, "status", None) == "success", f"the call ended with status {getattr(message, 'status', None)!r}"
    assert f"{STAND_IN_TEXT}, ana" in text, f"the call returned {content!r}"
    assert contacted == [], f"something outside loopback was contacted: {contacted}"
