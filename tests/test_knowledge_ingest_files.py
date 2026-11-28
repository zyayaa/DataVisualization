"""Static tests for item 002/04: PDF ingestion and the MCP `list` tool.

They read committed files (`knowledge/pyproject.toml`, `knowledge/uv.lock`,
`knowledge/ingest.py` and `knowledge/server.py` as text, every file under
`knowledge/`) and run the stack module under pytest without `STACK_TESTS`.
Nothing of the service is imported, and nothing touches Docker or `.env`.
Each test names its criterion (ACn) or edge case.
"""

import ast
import os
import re
import subprocess
import symtable
import sys
import xml.etree.ElementTree as ET

import tomllib
from packaging.requirements import Requirement

EMBEDDINGS_URL = "http://litellm:4000/v1/embeddings"
CORE_NAMES = {"chunk_pages", "stable_names", "reconcile", "DOCUMENT_PREFIX"}
# Third-party HTTP clients (and their transports) that ingest.py must not import.
HTTP_CLIENTS = {"requests", "httpx", "httpcore", "aiohttp", "urllib3", "httplib2", "pycurl", "niquests", "treq", "grequests", "h11", "h2"}
STDLIB_HTTP = {"urllib.request", "http.client"}
STACK_KNOWLEDGE_INGEST_TESTS = {
    "test_copied_pdf_appears_in_list",
    "test_changed_pdf_is_embedded_again",
    "test_deleted_pdf_leaves_list_and_database",
    "test_pdf_without_text_is_skipped",
    "test_restart_keeps_chunk_count",
    "test_embedding_outage_is_retried",
}


def _read(repo_root, relative) -> str:
    path = repo_root / relative
    assert path.is_file(), f"{relative} does not exist"
    return path.read_text(encoding="utf-8")


def _toml(repo_root, relative) -> dict:
    return tomllib.loads(_read(repo_root, relative))


def _imported_modules(tree) -> set[str]:
    """Every absolute module name imported anywhere in the tree, with its parents."""
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules = [node.module] + [f"{node.module}.{alias.name}" for alias in node.names]
        else:
            continue
        for module in modules:
            parts = module.split(".")
            names.update(".".join(parts[: i + 1]) for i in range(len(parts)))
    return names


# ---------------------------------------------------------------- AC1


def test_ac1_pypdf_is_declared_and_locked(repo_root):
    """AC1: `pypdf` is among the dependencies of `knowledge/pyproject.toml`, and `knowledge/uv.lock` locks it for the root package."""
    project = _toml(repo_root, "knowledge/pyproject.toml").get("project") or {}
    declared = {Requirement(str(d)).name.lower() for d in project.get("dependencies") or []}
    assert "pypdf" in declared, f"knowledge/pyproject.toml declares {sorted(declared)}, not pypdf"

    lock = _toml(repo_root, "knowledge/uv.lock")
    packages = {p.get("name"): p for p in lock.get("package", []) if isinstance(p, dict)}
    assert "pypdf" in packages, "knowledge/uv.lock does not lock pypdf"
    assert packages["pypdf"].get("version"), "knowledge/uv.lock locks pypdf without a version"
    root = packages.get(project.get("name")) or {}
    root_deps = {str(d.get("name")) for d in root.get("dependencies") or []}
    assert "pypdf" in root_deps, "the lock's knowledge package does not depend on pypdf"


# ---------------------------------------------------------------- AC2


def test_ac2_ingest_embeds_only_through_litellm_with_stdlib_and_core(repo_root):
    """AC2: `ingest.py` requests embeddings only from the proxy URL, with no third-party HTTP client, imports the four names from `core`; no file under `knowledge/` names `host.docker.internal` or `11435`."""
    text = _read(repo_root, "knowledge/ingest.py")
    tree = ast.parse(text)

    urls = set(re.findall(r"https?://[^\s\"'`)\]}>,]+", text))
    assert urls == {EMBEDDINGS_URL}, f"ingest.py names the URLs {sorted(urls)}, expected only {EMBEDDINGS_URL}"

    modules = _imported_modules(tree)
    clients = sorted(m for m in modules if m.split(".")[0] in HTTP_CLIENTS)
    assert clients == [], f"ingest.py imports third-party HTTP clients {clients}"
    assert modules & STDLIB_HTTP, "ingest.py imports neither urllib.request nor http.client to make the request"

    from_core = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "core"
        for alias in node.names
    }
    missing = sorted(CORE_NAMES - from_core)
    assert missing == [], f"ingest.py does not import {missing} from core"

    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", "knowledge"],
        check=True,
        cwd=repo_root,
        capture_output=True,
        text=True,
    ).stdout.splitlines()
    assert "knowledge/ingest.py" in listed, "knowledge/ingest.py is not among the files under knowledge/"
    port = re.compile(rb"(?<![0-9A-Za-z])11435(?![0-9A-Za-z])")
    offenders = []
    for relative in listed:
        path = repo_root / relative
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"host.docker.internal" in data or port.search(data):
            offenders.append(relative)
    assert offenders == [], f"files under knowledge/ that name host.docker.internal or 11435: {offenders}"


# ---------------------------------------------------------------- AC3


def test_ac3_stack_knowledge_ingest_tests_are_skipped_without_stack_tests(repo_root, tmp_path):
    """AC3: without `STACK_TESTS`, `tests/stack/test_knowledge_ingest.py` exits 0, runs nothing, and skips the six contract tests."""
    module = "tests/stack/test_knowledge_ingest.py"
    assert (repo_root / module).is_file(), f"{module} does not exist"
    env = {k: v for k, v in os.environ.items() if k != "STACK_TESTS"}
    report = tmp_path / "report.xml"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--junitxml={report}", module],
        check=False,
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, f"pytest exited {result.returncode}"
    outcomes = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        children = {child.tag for child in case}
        outcomes[case.get("name")] = "skipped" if "skipped" in children else "ran"
    ran = sorted(name for name, outcome in outcomes.items() if outcome != "skipped")
    assert ran == [], f"tests that ran without STACK_TESTS: {ran}"
    missing = sorted(STACK_KNOWLEDGE_INGEST_TESTS - {n for n, o in outcomes.items() if o == "skipped"})
    assert missing == [], f"contract tests not reported as skipped: {missing}"


# ---------------------------------------------------------------- edge case


def _registers_list_tool(call: ast.Call) -> bool:
    func = call.func
    callee = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
    if callee not in ("tool", "add_tool"):
        return False
    position = 0 if callee == "tool" else 1  # tool(name, ...) / add_tool(fn, name, ...)
    values = [k.value for k in call.keywords if k.arg == "name"]
    if len(call.args) > position:
        values.append(call.args[position])
    return any(isinstance(v, ast.Constant) and v.value == "list" for v in values)


def test_edge_list_tool_is_registered_without_shadowing_the_builtin(repo_root):
    """Edge case: `server.py` registers a tool under the name `list`, and binds no module-level name `list` that would shadow the builtin."""
    text = _read(repo_root, "knowledge/server.py")
    tree = ast.parse(text)
    registrations = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and _registers_list_tool(n)]
    assert registrations, "server.py registers no tool with name 'list' (tool(name='list') or add_tool(fn, name='list'))"

    try:
        symbol = symtable.symtable(text, "server.py", "exec").lookup("list")
    except KeyError:
        return
    assert not (symbol.is_assigned() or symbol.is_imported()), "server.py binds the module-level name 'list', shadowing the builtin"
