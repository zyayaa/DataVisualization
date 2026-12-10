"""Static tests for item 002/03: the `knowledge` service's files and Compose block.

They read committed files (`knowledge/pyproject.toml`, `knowledge/uv.lock`,
`knowledge/Dockerfile`, `knowledge/.dockerignore`, `knowledge/server.py` as
text, `compose.yaml`, `.gitignore`) and run the stack module under pytest
without `STACK_TESTS`. Nothing of the service is imported, and nothing touches
Docker or `.env`. Each test names its criterion (ACn) or edge case.
"""

import ast
import json
import os
import re
import shlex
import subprocess
import sys
import xml.etree.ElementTree as ET

import tomllib
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

MASTER_KEY = "LITELLM_MASTER_KEY"
PASSWORD_NAME = "KNOWLEDGE_DB_PASSWORD"
ALLOWED_HOSTS = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
ALLOWED_ORIGINS = ["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"]
STACK_KNOWLEDGE_SERVER_TESTS = {
    "test_knowledge_is_running",
    "test_schema_exists",
    "test_mcp_initialize_succeeds_on_loopback",
    "test_foreign_host_gets_421",
    "test_foreign_origin_gets_403",
    "test_loopback_origin_is_not_refused",
    "test_mcp_port_is_loopback_only",
    "test_lan_address_is_refused",
}
SERVICE_DEPENDENCIES = {"mcp", "psycopg", "pypdf"}


# ---------------------------------------------------------------- helpers


def _read(repo_root, relative) -> str:
    path = repo_root / relative
    assert path.is_file(), f"{relative} does not exist"
    return path.read_text(encoding="utf-8")


def _toml(repo_root, relative) -> dict:
    return tomllib.loads(_read(repo_root, relative))


def _lock_packages(lock) -> dict[str, dict]:
    return {p.get("name"): p for p in lock.get("package", []) if isinstance(p, dict)}


def _services(compose) -> dict:
    services = compose.get("services")
    assert isinstance(services, dict), "compose.yaml has no services mapping"
    return services


def _service(compose, name) -> dict:
    services = _services(compose)
    assert name in services, f"compose.yaml defines no service {name!r}"
    service = services[name]
    return service if isinstance(service, dict) else {}


def _environment(service) -> dict:
    env = service.get("environment") or {}
    if isinstance(env, dict):
        return dict(env)
    result = {}
    for entry in env:
        name, sep, value = str(entry).partition("=")
        result[name] = value if sep else None
    return result


def _string_values(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from _string_values(value)
    elif isinstance(node, list):
        for item in node:
            yield from _string_values(item)
    elif isinstance(node, str):
        yield node


def _interpolates(node, name) -> bool:
    pattern = re.compile(r"\$\{" + re.escape(name) + r"(?![A-Za-z0-9_])")
    return any(pattern.search(v.replace("$$", "")) for v in _string_values(node))


def _volume(entry) -> tuple[str, str, bool]:
    """(normalised source, target, read_only) of a short or long volume entry."""
    if isinstance(entry, dict):
        source, target = str(entry.get("source", "")), str(entry.get("target", ""))
        read_only = bool(entry.get("read_only", False))
    else:
        parts = str(entry).split(":")
        source, target = (parts[0], parts[1]) if len(parts) > 1 else ("", parts[0])
        modes = parts[2].split(",") if len(parts) > 2 else []
        read_only = "ro" in modes and "rw" not in modes
    return (os.path.normpath(source) if source else "", target, read_only)


def _normalise_port(entry):
    """(host_ip, published, target) for a short or long port entry."""
    if isinstance(entry, dict):
        return (str(entry.get("host_ip", "")), str(entry.get("published", "")), str(entry.get("target", "")))
    parts = str(entry).split("/", 1)[0].split(":")
    if len(parts) == 3:
        return tuple(parts)
    if len(parts) == 2:
        return ("", parts[0], parts[1])
    return ("", "", parts[0])


def _git(repo_root, *args):
    return subprocess.run(["git", *args], check=False, cwd=repo_root, capture_output=True, text=True)


def _dockerfile_instructions(text) -> list[tuple[str, str]]:
    """(INSTRUCTION, arguments) per instruction; continuations joined, comments dropped."""
    instructions, pending = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if not pending and (not line or line.startswith("#")):
            continue
        if line.startswith("#"):
            continue
        if line.endswith("\\"):
            pending += line[:-1] + " "
            continue
        full = (pending + line).strip()
        pending = ""
        if full:
            keyword, _, rest = full.partition(" ")
            instructions.append((keyword.upper(), rest.strip()))
    if pending.strip():
        keyword, _, rest = pending.strip().partition(" ")
        instructions.append((keyword.upper(), rest.strip()))
    return instructions


def _run_segments(dockerfile_text) -> list[list[str]]:
    """Token lists of every simple command in the RUN instructions."""
    segments = []
    for keyword, rest in _dockerfile_instructions(dockerfile_text):
        if keyword != "RUN":
            continue
        while rest.startswith("--"):  # RUN --mount=... flags
            _, _, rest = rest.partition(" ")
            rest = rest.lstrip()
        if rest.startswith("["):
            try:
                segments.append([str(t) for t in json.loads(rest)])
                continue
            except ValueError:
                pass
        for part in re.split(r"&&|\|\||;|\|", rest):
            try:
                tokens = shlex.split(part)
            except ValueError:
                tokens = part.split()
            if tokens:
                segments.append(tokens)
    return segments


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


# ---------------------------------------------------------------- knowledge project


def test_ac1_pyproject_and_lock_declare_mcp_2_and_psycopg(repo_root):
    """AC1 (amended by item 04, ADR 0016): `requires-python` is `>=3.15`; dependencies exactly `mcp` (2.x), `psycopg` without `binary` and `pypdf`; the lock locks all three."""
    project = _toml(repo_root, "knowledge/pyproject.toml").get("project") or {}
    assert project.get("requires-python") == ">=3.15", f"requires-python is {project.get('requires-python')!r}"
    requirements = [Requirement(str(d)) for d in project.get("dependencies") or []]
    names = sorted(r.name.lower() for r in requirements)
    assert names == ["mcp", "psycopg", "pypdf"], f"runtime dependencies are {names}, expected exactly mcp, psycopg and pypdf"
    by_name = {r.name.lower(): r for r in requirements}
    assert "binary" not in {e.lower() for e in by_name["psycopg"].extras}, "psycopg is declared with the binary extra"

    packages = _lock_packages(_toml(repo_root, "knowledge/uv.lock"))
    for name in ("mcp", "psycopg", "pypdf"):
        assert name in packages, f"knowledge/uv.lock does not lock {name}"
    assert "psycopg-binary" not in packages, "knowledge/uv.lock locks psycopg-binary"
    locked_mcp = str(packages["mcp"].get("version", ""))
    assert locked_mcp.startswith("2."), f"knowledge/uv.lock locks mcp {locked_mcp}, not 2.x"
    spec: SpecifierSet = by_name["mcp"].specifier
    assert str(spec), "mcp is declared without a version constraint, so it is not held to 2.x"
    assert spec.contains(locked_mcp), f"the mcp constraint {spec} does not admit the locked {locked_mcp}"
    for outside in ("1.99.99", "3.0.0"):
        assert not spec.contains(outside), f"the mcp constraint {spec} admits {outside}, not only 2.x"


def test_ac1_edge_lock_is_generated_for_this_project_and_root_untouched(repo_root):
    """AC1 edge case (amended by item 04: root depends on exactly mcp, psycopg, pypdf): `knowledge/uv.lock` is uv's lock of `knowledge/pyproject.toml`; the root project names none of the service's dependencies."""
    project = _toml(repo_root, "knowledge/pyproject.toml").get("project") or {}
    lock = _toml(repo_root, "knowledge/uv.lock")
    assert isinstance(lock.get("version"), int), "knowledge/uv.lock has no uv lock format version"
    assert lock.get("requires-python") == ">=3.15", "knowledge/uv.lock was not resolved for requires-python >=3.15"
    roots = [p for p in lock.get("package", []) if p.get("source") in ({"virtual": "."}, {"editable": "."})]
    assert len(roots) == 1, "knowledge/uv.lock holds no single root package for knowledge/"
    assert roots[0].get("name") == project.get("name"), "the lock's root package is not the knowledge project"
    locked_deps = sorted(str(d.get("name")) for d in roots[0].get("dependencies") or [])
    assert locked_deps == ["mcp", "psycopg", "pypdf"], f"the lock's root package depends on {locked_deps}"

    root_deps = {Requirement(str(d)).name.lower() for d in (_toml(repo_root, "pyproject.toml").get("project") or {}).get("dependencies") or []}
    assert root_deps.isdisjoint(SERVICE_DEPENDENCIES), "the root pyproject.toml names a knowledge service dependency"
    root_locked = set(_lock_packages(_toml(repo_root, "uv.lock")))
    # amended by item 003/01: `langchain[mcp]` brings `mcp` into the root lock
    leaked = sorted(root_locked & {"psycopg", "pypdf", "psycopg-binary"})
    assert leaked == [], f"the root uv.lock locks {leaked}"


def test_ac2_dockerfile_and_dockerignore(repo_root):
    """AC2: Dockerfile starts `FROM python:3.15-slim`, installs `libpq5`, `pip`-installs `uv`, runs `uv sync --frozen`; `.dockerignore` excludes `pdfs`, `.venv`."""
    text = _read(repo_root, "knowledge/Dockerfile")
    instructions = _dockerfile_instructions(text)
    assert instructions, "knowledge/Dockerfile holds no instruction"
    keyword, rest = instructions[0]
    assert keyword == "FROM", f"the first instruction is {keyword}, not FROM"
    image = next((t for t in rest.split() if not t.startswith("--")), "")
    assert re.fullmatch(r"python:3\.15-slim(@sha256:[0-9a-f]+)?", image), f"the base image is {image}"

    segments = _run_segments(text)
    assert any(
        {"apt-get", "apt"} & set(s) and "install" in s and any(re.fullmatch(r"libpq5(=\S+)?", t) for t in s)
        for s in segments
    ), "no RUN installs libpq5 with apt"
    assert any(
        any(re.fullmatch(r"(\S*/)?pip3?", t) for t in s)
        and "install" in s
        and any(re.fullmatch(r"uv([=<>~!]\S*)?", t) for t in s)
        for s in segments
    ), "no RUN installs uv with pip"
    assert any(
        any(
            re.fullmatch(r"(\S*/)?uv", s[i]) and s[i + 1] == "sync" and "--frozen" in s[i + 2 :]
            for i in range(len(s) - 1)
        )
        for s in segments
    ), "no RUN runs uv sync --frozen"

    ignore = _read(repo_root, "knowledge/.dockerignore").splitlines()
    rules = [line.strip() for line in ignore if line.strip() and not line.strip().startswith("#")]
    excluded = {re.sub(r"/(\*\*?)?$", "", r.lstrip("/")) for r in rules if not r.startswith("!")}
    for name in ("pdfs", ".venv"):
        assert name in excluded, f"knowledge/.dockerignore does not exclude {name}"
        reincluded = [r for r in rules if r.startswith("!") and r[1:].lstrip("/").startswith(name)]
        assert reincluded == [], f"knowledge/.dockerignore re-includes {reincluded}"


def test_ac5_pdfs_are_ignored_and_gitkeep_is_tracked(repo_root):
    """AC5: a rule of the committed `.gitignore` ignores `knowledge/pdfs/report.pdf`; `knowledge/pdfs/.gitkeep` is tracked, not ignored."""
    path = "knowledge/pdfs/report.pdf"
    assert _git(repo_root, "ls-files", "--error-unmatch", ".gitignore").returncode == 0, ".gitignore is not tracked"
    verbose = _git(repo_root, "check-ignore", "-v", "--no-index", path)
    assert verbose.returncode == 0, f"{path} is not ignored by git"
    rule = verbose.stdout.strip().split("\t", 1)[0]
    source, _, rest = rule.partition(":")
    _, _, pattern = rest.partition(":")
    assert source == ".gitignore", f"the rule that ignores {path} comes from {source!r}, not the committed .gitignore"
    assert not pattern.startswith("!"), f"the deciding rule for {path} is a negation"

    gitkeep = "knowledge/pdfs/.gitkeep"
    assert _git(repo_root, "ls-files", "--error-unmatch", gitkeep).returncode == 0, f"{gitkeep} is not tracked"
    assert _git(repo_root, "check-ignore", "-q", "--no-index", gitkeep).returncode == 1, f"{gitkeep} is ignored"


def test_ac5_edge_gitkeep_is_the_only_committed_file_in_pdfs(repo_root):
    """AC5 edge case: `.gitkeep` is the only file under `knowledge/pdfs/` that git tracks."""
    tracked = _git(repo_root, "ls-files", "--", "knowledge/pdfs").stdout.split()
    assert tracked == ["knowledge/pdfs/.gitkeep"], f"tracked under knowledge/pdfs/: {tracked}"


# ---------------------------------------------------------------- compose.yaml


def test_ac3_knowledge_compose_block(compose):
    """AC3: build `./knowledge`, environment exactly the two `${NAME:?…}`, one volume `./knowledge/pdfs:/pdfs:ro`, the two `depends_on`, master key scope."""
    knowledge = _service(compose, "knowledge")
    build = knowledge.get("build")
    context = build.get("context") if isinstance(build, dict) else build
    assert isinstance(context, str) and os.path.normpath(context) == "knowledge", f"build context is {context!r}"

    env = _environment(knowledge)
    # Amended after epic 002: the embeddings URL is configurable, as a plain value (no secret, no .env entry).
    assert sorted(env) == sorted([MASTER_KEY, PASSWORD_NAME, "KNOWLEDGE_EMBEDDINGS_URL"]), f"knowledge environment names are {sorted(env)}"
    assert env["KNOWLEDGE_EMBEDDINGS_URL"] == "http://litellm:4000/v1/embeddings", "KNOWLEDGE_EMBEDDINGS_URL is not the proxy's embeddings endpoint"
    for name in (MASTER_KEY, PASSWORD_NAME):
        assert re.fullmatch(r"\$\{" + name + r":\?[^}]+\}", str(env[name])), f"knowledge {name} is not ${{{name}:?message}}"

    volumes = [_volume(v) for v in knowledge.get("volumes") or []]
    assert volumes == [("knowledge/pdfs", "/pdfs", True)], f"knowledge volumes are {volumes}"

    depends = knowledge.get("depends_on")
    assert isinstance(depends, dict), "knowledge depends_on is not a mapping with conditions"
    assert (depends.get("vectordb") or {}).get("condition") == "service_healthy", "knowledge does not wait for a healthy vectordb"
    assert (depends.get("litellm") or {}).get("condition") == "service_started", "knowledge does not wait for litellm to start"

    using = sorted(n for n, s in _services(compose).items() if _interpolates(s, MASTER_KEY))
    outside = sorted(set(using) - {"litellm", "knowledge"})
    assert outside == [], f"{MASTER_KEY} is interpolated in {outside}"


def test_ac3_edge_epic001_ac11_ac12_hold_for_knowledge(compose):
    """AC3 edge case (epic 001 `test_ac11`, `test_ac12`): `knowledge` has no `env_file`, no bare pass-through, no root/`.env`/socket mount."""
    knowledge = _service(compose, "knowledge")
    assert "env_file" not in knowledge, "knowledge has env_file"
    bare = sorted(k for k, v in _environment(knowledge).items() if v is None)
    assert bare == [], f"knowledge environment entries with no value: {bare}"
    sources = [s for s, _, _ in (_volume(v) for v in knowledge.get("volumes") or [])]
    forbidden = [s for s in sources if s in (".", "", ".env", "/var/run/docker.sock", "/run/docker.sock") or s.startswith("..")]
    assert forbidden == [], f"knowledge mounts {forbidden}"


def test_ac4_published_ports_are_loopback_4000_and_8765(compose):
    """AC4: across all services the published ports are exactly `127.0.0.1:4000:4000` on `litellm`, `127.0.0.1:8765:8765` on `knowledge` and `127.0.0.1:4318:4318` on `lens` (the host agent sends traces there)."""
    published = sorted(
        (name, _normalise_port(entry))
        for name, service in _services(compose).items()
        for entry in ((service or {}).get("ports") or [])
    )
    assert published == [
        ("knowledge", ("127.0.0.1", "8765", "8765")),
        ("lens", ("127.0.0.1", "4318", "4318")),
        ("litellm", ("127.0.0.1", "4000", "4000")),
    ], f"published ports are {published}"


# ---------------------------------------------------------------- knowledge/server.py


def _module_literals(tree) -> dict[str, ast.AST]:
    names = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names[target.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            names[node.target.id] = node.value
    return names


def _callee(call: ast.Call) -> str:
    func = call.func
    return func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""


def test_ac6_server_passes_loopback_transport_security(repo_root):
    """AC6: `server.py` (read as text) passes a `TransportSecuritySettings` with protection on and exactly the loopback hosts and origins."""
    tree = ast.parse(_read(repo_root, "knowledge/server.py"))
    literals = _module_literals(tree)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    settings = [c for c in calls if _callee(c) == "TransportSecuritySettings"]
    assert len(settings) == 1, f"server.py builds {len(settings)} TransportSecuritySettings, expected 1"
    call = settings[0]
    keywords = {k.arg: k.value for k in call.keywords if k.arg}

    def value(name):
        assert name in keywords, f"TransportSecuritySettings is not given {name}"
        node = keywords[name]
        if isinstance(node, ast.Name) and node.id in literals:
            node = literals[node.id]
        try:
            return ast.literal_eval(node)
        except ValueError:
            raise AssertionError(f"{name} is not a literal value in server.py") from None

    assert value("enable_dns_rebinding_protection") is True, "DNS-rebinding protection is not on"
    hosts, origins = value("allowed_hosts"), value("allowed_origins")
    assert isinstance(hosts, (list, tuple)) and sorted(hosts) == sorted(ALLOWED_HOSTS) and len(hosts) == 3, f"allowed_hosts is {hosts}"
    assert isinstance(origins, (list, tuple)) and sorted(origins) == sorted(ALLOWED_ORIGINS) and len(origins) == 3, f"allowed_origins is {origins}"

    bound = {
        t.id
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign) and n.value is call
        for t in n.targets
        if isinstance(t, ast.Name)
    } | {
        n.target.id
        for n in ast.walk(tree)
        if isinstance(n, ast.AnnAssign) and n.value is call and isinstance(n.target, ast.Name)
    }
    passed = [
        k
        for c in calls
        for k in c.keywords
        if k.arg == "transport_security" and (k.value is call or (isinstance(k.value, ast.Name) and k.value.id in bound))
    ]
    assert passed, "server.py does not pass these settings as transport_security"


# ---------------------------------------------------------------- stack suite contract


def test_ac7_stack_knowledge_server_tests_are_skipped_without_stack_tests(repo_root, tmp_path):
    """AC7: without `STACK_TESTS`, `tests/stack/test_knowledge_server.py` exits 0, runs nothing, skips the eight contract tests."""
    module = "tests/stack/test_knowledge_server.py"
    assert (repo_root / module).is_file(), f"{module} does not exist"
    returncode, outcomes = _run_pytest_junit(repo_root, tmp_path, module)
    assert returncode == 0, f"pytest exited {returncode}"
    ran = sorted(name for name, outcome in outcomes.items() if outcome != "skipped")
    assert ran == [], f"tests that ran without STACK_TESTS: {ran}"
    missing = sorted(STACK_KNOWLEDGE_SERVER_TESTS - {n for n, o in outcomes.items() if o == "skipped"})
    assert missing == [], f"contract tests not reported as skipped: {missing}"
