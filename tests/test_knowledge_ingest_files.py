"""Static tests for item 002/04: the ingestion files of the `knowledge` service.

They parse `knowledge/pyproject.toml` and `knowledge/uv.lock`, read
`knowledge/ingest.py` and the other files under `knowledge/` as text, and run
the stack module under pytest without `STACK_TESTS`. Nothing of the service is
imported, and nothing touches Docker or `.env`. Each test names its criterion.
"""

import ast
import os
import re
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

import tomllib
from packaging.requirements import Requirement

EMBEDDINGS_URL = "http://litellm:4000/v1/embeddings"
CORE_NAMES = {"chunk_pages", "stable_names", "reconcile", "DOCUMENT_PREFIX"}
# Non-standard-library modules ingest.py may import: the sibling core module and its declared non-HTTP dependencies.
ALLOWED_THIRD_PARTY = {"core", "pypdf", "psycopg"}
HTTP_CLIENTS = {"requests", "httpx", "aiohttp", "urllib3", "httplib2", "pycurl", "treq", "niquests", "grequests", "httpcore"}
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


def test_ac1_pypdf_is_declared_and_locked(repo_root):
    """AC1: `pypdf` is among the runtime dependencies of `knowledge/pyproject.toml`, and `knowledge/uv.lock` locks it for that project."""
    project = _toml(repo_root, "knowledge/pyproject.toml").get("project") or {}
    names = {Requirement(str(d)).name.lower() for d in project.get("dependencies") or []}
    assert "pypdf" in names, f"knowledge/pyproject.toml declares {sorted(names)}, not pypdf"

    lock = _toml(repo_root, "knowledge/uv.lock")
    packages = {p.get("name"): p for p in lock.get("package", []) if isinstance(p, dict)}
    assert "pypdf" in packages, "knowledge/uv.lock does not lock pypdf"
    assert packages["pypdf"].get("version"), "knowledge/uv.lock locks pypdf without a version"
    roots = [p for p in packages.values() if p.get("source") in ({"virtual": "."}, {"editable": "."})]
    assert len(roots) == 1, "knowledge/uv.lock holds no single root package for knowledge/"
    root_deps = {str(d.get("name")) for d in roots[0].get("dependencies") or []}
    assert "pypdf" in root_deps, f"the lock's root package depends on {sorted(root_deps)}, not pypdf"


def test_ac1_edge_lock_is_uv_lock_of_the_project(repo_root):
    """AC1 edge case: `knowledge/uv.lock` is regenerated with `uv lock`, so it locks pypdf and `uv lock --check` in `knowledge/` agrees with it."""
    lock = _toml(repo_root, "knowledge/uv.lock")
    assert "pypdf" in {p.get("name") for p in lock.get("package", []) if isinstance(p, dict)}, "knowledge/uv.lock does not lock pypdf"
    uv = shutil.which("uv")
    assert uv, "uv is not on PATH"
    result = subprocess.run([uv, "lock", "--check"], check=False, cwd=repo_root / "knowledge", capture_output=True, text=True, timeout=300)
    assert result.returncode == 0, f"uv lock --check in knowledge/ exited {result.returncode}: {result.stderr.strip()[-500:]}"


def _registers_tool_named(call: ast.Call, name: str) -> bool:
    func = call.func
    method = func.attr if isinstance(func, ast.Attribute) else ""
    keyword = next((k.value for k in call.keywords if k.arg == "name"), None)
    position = {"tool": 0, "add_tool": 1}.get(method)
    if keyword is None and position is not None and len(call.args) > position:
        keyword = call.args[position]
    return method in ("tool", "add_tool") and isinstance(keyword, ast.Constant) and keyword.value == name


def test_edge_list_tool_is_registered_without_shadowing_the_builtin(repo_root):
    """Edge case: `server.py` registers a tool under the name `list` and never binds the name `list`, so the builtin keeps working."""
    tree = ast.parse(_read(repo_root, "knowledge/server.py"))
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    assert any(_registers_tool_named(c, "list") for c in calls), "server.py registers no tool named 'list' with .tool(...) or .add_tool(...)"
    bindings = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and node.name == "list":
            bindings.append(f"def/class at line {node.lineno}")
        elif isinstance(node, ast.Name) and node.id == "list" and isinstance(node.ctx, (ast.Store, ast.Del)):
            bindings.append(f"assignment at line {node.lineno}")
        elif isinstance(node, ast.arg) and node.arg == "list":
            bindings.append(f"parameter at line {node.lineno}")
        elif isinstance(node, ast.alias) and (node.asname or node.name) == "list":
            bindings.append(f"import at line {node.lineno}")
    assert bindings == [], f"server.py binds the name list: {bindings}"


def _files_under_knowledge(repo_root) -> list[str]:
    """Tracked files plus untracked files git does not ignore (so `.venv/`, `pdfs/` and caches are out)."""
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", "knowledge"],
        check=True,
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    return sorted({line for line in result.stdout.splitlines() if (repo_root / line).is_file()})


def test_ac2_ingest_uses_the_proxy_with_the_standard_library_and_core(repo_root):
    """AC2: `ingest.py` asks only `http://litellm:4000/v1/embeddings`, imports no non-stdlib HTTP client, imports the four names from `core`; no file under `knowledge/` names `host.docker.internal` or `11435`."""
    text = _read(repo_root, "knowledge/ingest.py")
    tree = ast.parse(text)

    constants = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert EMBEDDINGS_URL in constants, f"ingest.py holds no string literal {EMBEDDINGS_URL!r}"
    urls = {u.rstrip(".,;:") for u in re.findall(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s\"'`)\]}>]+", text)}
    assert urls == {EMBEDDINGS_URL}, f"ingest.py names the URLs {sorted(urls)}, not only {EMBEDDINGS_URL}"

    imported = set()
    from_core = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "ingest.py uses a relative import; knowledge/ is not a package"
            imported.add((node.module or "").split(".")[0])
            if node.module == "core":
                from_core |= {alias.name for alias in node.names}
    clients = sorted(imported & HTTP_CLIENTS)
    assert clients == [], f"ingest.py imports the HTTP clients {clients}"
    outside = sorted(imported - set(sys.stdlib_module_names) - ALLOWED_THIRD_PARTY)
    assert outside == [], f"ingest.py imports modules outside the standard library, core, pypdf and psycopg: {outside}"
    missing = sorted(CORE_NAMES - from_core)
    assert missing == [], f"ingest.py does not import {missing} from core"

    files = _files_under_knowledge(repo_root)
    assert "knowledge/ingest.py" in files, "git does not see knowledge/ingest.py"
    port = re.compile(rb"(?<![0-9A-Za-z])11435(?![0-9A-Za-z])")
    naming = sorted(
        f
        for f in files
        if b"host.docker.internal" in (data := (repo_root / f).read_bytes()) or port.search(data)
    )
    assert naming == [], f"files under knowledge/ that name host.docker.internal or 11435: {naming}"


def _run_pytest_junit(repo_root, tmp_path, module) -> tuple[int, dict[str, str]]:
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
    outcomes = {}
    if report.is_file():
        for case in ET.parse(report).getroot().iter("testcase"):
            children = {child.tag for child in case}
            if "skipped" in children:
                outcomes[case.get("name")] = "skipped"
            elif children & {"failure", "error"}:
                outcomes[case.get("name")] = "failed"
            else:
                outcomes[case.get("name")] = "ran"
    return result.returncode, outcomes


def test_ac3_stack_knowledge_ingest_tests_are_skipped_without_stack_tests(repo_root, tmp_path):
    """AC3: without `STACK_TESTS`, `tests/stack/test_knowledge_ingest.py` exits 0, runs nothing, skips the six contract tests."""
    module = "tests/stack/test_knowledge_ingest.py"
    assert (repo_root / module).is_file(), f"{module} does not exist"
    returncode, outcomes = _run_pytest_junit(repo_root, tmp_path, module)
    assert returncode == 0, f"pytest exited {returncode}"
    ran = sorted(name for name, outcome in outcomes.items() if outcome != "skipped")
    assert ran == [], f"tests that ran without STACK_TESTS: {ran}"
    missing = sorted(STACK_KNOWLEDGE_INGEST_TESTS - {n for n, o in outcomes.items() if o == "skipped"})
    assert missing == [], f"contract tests not reported as skipped: {missing}"
