"""Static tests for item 002/04: ingestion of `knowledge/pdfs/` and the MCP `list` tool.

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
import sys
import xml.etree.ElementTree as ET

import tomllib
from packaging.requirements import Requirement

EMBEDDINGS_URL = "http://litellm:4000/v1/embeddings"
CORE_NAMES = {"chunk_pages", "stable_names", "reconcile", "DOCUMENT_PREFIX"}
# Non-standard-library modules ingest.py may import: the service's own core and its declared dependencies.
ALLOWED_NON_STDLIB = {"core", "mcp", "psycopg", "pypdf"}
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


# ---------------------------------------------------------------- AC1


def test_ac1_pyproject_declares_pypdf_and_lock_locks_it(repo_root):
    """AC1 (and edge case: the lock is uv's lock of this project): `pypdf` is declared, locked, and a dependency of the lock's root package."""
    project = _toml(repo_root, "knowledge/pyproject.toml").get("project") or {}
    requirements = {Requirement(str(d)).name.lower(): Requirement(str(d)) for d in project.get("dependencies") or []}
    assert "pypdf" in requirements, f"knowledge/pyproject.toml declares {sorted(requirements)}, not pypdf"

    lock = _toml(repo_root, "knowledge/uv.lock")
    packages = {p.get("name"): p for p in lock.get("package", []) if isinstance(p, dict)}
    assert "pypdf" in packages, "knowledge/uv.lock does not lock pypdf"
    locked = str(packages["pypdf"].get("version", ""))
    assert requirements["pypdf"].specifier.contains(locked), (
        f"the pypdf constraint {requirements['pypdf'].specifier} does not admit the locked {locked}"
    )
    roots = [p for p in lock.get("package", []) if p.get("source") in ({"virtual": "."}, {"editable": "."})]
    assert len(roots) == 1 and roots[0].get("name") == project.get("name"), "knowledge/uv.lock holds no root package for knowledge/"
    root_deps = {str(d.get("name")) for d in roots[0].get("dependencies") or []}
    assert "pypdf" in root_deps, f"the lock's root package depends on {sorted(root_deps)}, not pypdf: run `uv lock` in knowledge/"


# ---------------------------------------------------------------- AC2


def _knowledge_files(repo_root) -> list[str]:
    """Tracked and untracked, not ignored, files under knowledge/."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", "knowledge"],
        check=True,
        cwd=repo_root,
        capture_output=True,
        text=True,
    ).stdout.split()
    return sorted({f for f in out if (repo_root / f).is_file()})


def test_ac2_ingest_uses_proxy_stdlib_http_and_core(repo_root):
    """AC2: `ingest.py` embeds only via the proxy URL with the standard library, imports the four names from `core`; nothing under `knowledge/` names the host Ollama."""
    text = _read(repo_root, "knowledge/ingest.py")
    tree = ast.parse(text)

    urls = set(re.findall(r"https?://[^\s\"'`)]*", text))
    assert EMBEDDINGS_URL in text, f"ingest.py does not name {EMBEDDINGS_URL}"
    others = sorted(u for u in urls if u != EMBEDDINGS_URL)
    assert others == [], f"ingest.py names other URLs: {others}"

    modules = set()
    from_core = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module)
            if node.module == "core":
                from_core.update(alias.name for alias in node.names)
    outside = sorted(m for m in modules if m.split(".")[0] not in sys.stdlib_module_names | ALLOWED_NON_STDLIB)
    assert outside == [], f"ingest.py imports modules outside the standard library and the service's dependencies: {outside}"
    assert modules & {"urllib.request", "http.client", "urllib", "http"}, "ingest.py imports no standard-library HTTP client"
    missing = sorted(CORE_NAMES - from_core)
    assert missing == [], f"ingest.py does not import {missing} from core"

    files = _knowledge_files(repo_root)
    assert "knowledge/ingest.py" in files, "knowledge/ingest.py is not among the files under knowledge/"
    port = re.compile(r"(?<![0-9A-Fa-f])11435(?![0-9A-Fa-f])")  # a port, not a run of digits inside a hash or size
    offenders = []
    for relative in files:
        try:
            content = (repo_root / relative).read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if "host.docker.internal" in content or port.search(content):
            offenders.append(relative)
    assert offenders == [], f"files under knowledge/ name host.docker.internal or 11435: {offenders}"


# ---------------------------------------------------------------- AC3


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


# ---------------------------------------------------------------- edge case: the `list` tool name


def _callee(node) -> str:
    func = node.func if isinstance(node, ast.Call) else node
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


def _name_keyword(call: ast.Call):
    for keyword in call.keywords:
        if keyword.arg == "name" and isinstance(keyword.value, ast.Constant):
            return keyword.value.value
    return None


def test_edge_list_tool_is_registered_without_shadowing_the_builtin(repo_root):
    """Edge case: `server.py` registers an MCP tool named `list` and does not rebind the builtin `list` at module level."""
    tree = ast.parse(_read(repo_root, "knowledge/server.py"))

    registered = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _callee(node) in {"tool", "add_tool"}:
            name = _name_keyword(node)
            if name is not None:
                registered.add(name)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for decorator in node.decorator_list:
                if _callee(decorator) == "tool" and not (isinstance(decorator, ast.Call) and _name_keyword(decorator)):
                    registered.add(node.name)
    assert "list" in registered, f"server.py registers tools {sorted(registered)}, none named list"

    bound = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            bound.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            bound.update(t.id for t in targets if isinstance(t, ast.Name))
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            bound.update((a.asname or a.name).split(".")[0] for a in node.names)
    assert "list" not in bound, "server.py binds the name list at module level, shadowing the builtin"
