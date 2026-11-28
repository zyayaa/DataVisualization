"""Static tests for item 002/01: the embedding alias and the `vectordb` service.

They read committed files only (`compose.yaml`, `env.example`,
`litellm/config.yaml`) and run the stack module under pytest without
`STACK_TESTS`. They never touch Docker or `.env`. Each test names its criterion.
"""

import os
import re
import shlex
import subprocess
import sys
import xml.etree.ElementTree as ET

PASSWORD_NAME = "KNOWLEDGE_DB_PASSWORD"
DATA_DIR = "/var/lib/postgresql/data"
HAIKU_ENTRY = {
    "model_name": "haiku",
    "litellm_params": {
        "model": "anthropic/claude-haiku-5-5",
        "api_key": "os.environ/ANTHROPIC_API_KEY",
    },
}
STACK_VECTORDB_TESTS = {
    "test_vectordb_is_healthy",
    "test_vector_extension_is_available",
    "test_vectordb_publishes_no_port",
    "test_databases_use_separate_volumes",
    "test_sandbox_cannot_reach_vectordb",
    "test_proxy_embeds_with_768_values",
}


# ---------------------------------------------------------------- helpers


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


def _volume_mounts(service):
    """Yield (source, target) for each entry of a service's `volumes`."""
    for entry in service.get("volumes") or []:
        if isinstance(entry, dict):
            yield (str(entry.get("source", "")), str(entry.get("target", "")))
        else:
            parts = str(entry).split(":")
            yield ("", parts[0]) if len(parts) == 1 else (parts[0], parts[1])


def _string_values(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from _string_values(value)
    elif isinstance(node, list):
        for item in node:
            yield from _string_values(item)
    elif isinstance(node, str):
        yield node


def _all_keys(node):
    if isinstance(node, dict):
        for key, value in node.items():
            yield str(key)
            yield from _all_keys(value)
    elif isinstance(node, list):
        for item in node:
            yield from _all_keys(item)


def _interpolates(node, name) -> bool:
    pattern = re.compile(r"\$\{" + re.escape(name) + r"(?![A-Za-z0-9_])")
    return any(pattern.search(v.replace("$$", "")) for v in _string_values(node))


def _env_example_entries(repo_root) -> tuple[list[str], dict[str, tuple[int, str]]]:
    path = repo_root / "env.example"
    assert path.is_file(), "env.example does not exist"
    lines = path.read_text(encoding="utf-8").splitlines()
    entries = {}
    for index, raw in enumerate(lines):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        name, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        entries[name.strip()] = (index, value)
    return lines, entries


def _model_entries(proxy_config) -> list[dict]:
    entries = proxy_config.get("model_list") or []
    assert isinstance(entries, list), "model_list is not a list"
    return [e for e in entries if isinstance(e, dict)]


def _embedding_entry(proxy_config) -> dict:
    found = [e for e in _model_entries(proxy_config) if e.get("model_name") == "nomic-embed-text"]
    assert len(found) == 1, f"litellm/config.yaml has {len(found)} entries for nomic-embed-text, expected 1"
    return found[0]


def _healthcheck_command(test) -> list[str]:
    """The command of a Compose health check `test` as a token list."""
    if isinstance(test, str):
        return shlex.split(test)
    if isinstance(test, list) and test:
        kind, rest = str(test[0]), [str(part) for part in test[1:]]
        if kind == "CMD-SHELL":
            return shlex.split(" ".join(rest))
        if kind == "CMD":
            return rest
    return []


# ---------------------------------------------------------------- compose.yaml


def test_ac1_vectordb_image_environment_no_ports_and_password_scope(compose):
    """AC1: `vectordb` image, user, database, password interpolation, no `ports`; the password only in `vectordb`/`knowledge`."""
    vectordb = _service(compose, "vectordb")
    assert vectordb.get("image") == "pgvector/pgvector:0.8.7-pg16", "vectordb image is not pgvector/pgvector:0.8.7-pg16"
    env = _environment(vectordb)
    assert env.get("POSTGRES_USER") == "knowledge", "vectordb POSTGRES_USER is not knowledge"
    assert env.get("POSTGRES_DB") == "knowledge", "vectordb POSTGRES_DB is not knowledge"
    assert re.fullmatch(r"\$\{KNOWLEDGE_DB_PASSWORD:\?[^}]+\}", str(env.get("POSTGRES_PASSWORD"))), (
        "vectordb POSTGRES_PASSWORD is not ${KNOWLEDGE_DB_PASSWORD:?message}"
    )
    assert "ports" not in vectordb, "vectordb declares ports"
    using = sorted(n for n, s in _services(compose).items() if _interpolates(s, PASSWORD_NAME))
    outside = sorted(set(using) - {"vectordb", "knowledge"})
    assert outside == [], f"{PASSWORD_NAME} is interpolated in {outside}"


def test_ac2_knowledge_pgdata_is_mounted_by_vectordb_only(compose):
    """AC2: `knowledge_pgdata` declared, mounted by `vectordb` at the data dir and by no other; `vectordb` skips `litellm_pgdata`."""
    declared = compose.get("volumes") or {}
    assert "knowledge_pgdata" in declared, "named volume knowledge_pgdata is not declared"
    mounts = list(_volume_mounts(_service(compose, "vectordb")))
    targets = [t for s, t in mounts if s == "knowledge_pgdata"]
    assert targets == [DATA_DIR], f"vectordb mounts knowledge_pgdata at {targets}, expected {DATA_DIR}"
    others = sorted(
        name
        for name, service in _services(compose).items()
        if name != "vectordb" and any(s == "knowledge_pgdata" for s, _ in _volume_mounts(service or {}))
    )
    assert others == [], f"knowledge_pgdata is also mounted by {others}"
    assert not any(s == "litellm_pgdata" for s, _ in mounts), "vectordb mounts litellm_pgdata"


def test_ac3_vectordb_health_check(compose):
    """AC3: `vectordb` health check runs `pg_isready -U knowledge -d knowledge`, interval 5s, timeout 5s, 10 retries."""
    healthcheck = _service(compose, "vectordb").get("healthcheck")
    assert isinstance(healthcheck, dict), "vectordb declares no healthcheck"
    assert not healthcheck.get("disable", False), "vectordb healthcheck is disabled"
    command = _healthcheck_command(healthcheck.get("test"))
    assert command == ["pg_isready", "-U", "knowledge", "-d", "knowledge"], f"health check command is {command}"
    assert str(healthcheck.get("interval")) == "5s", "interval is not 5s"
    assert str(healthcheck.get("timeout")) == "5s", "timeout is not 5s"
    assert healthcheck.get("retries") == 10, "retries is not 10"


# ---------------------------------------------------------------- env.example


def test_ac4_env_example_defines_the_knowledge_password(repo_root):
    """AC4: `env.example` defines `KNOWLEDGE_DB_PASSWORD`, a comment directly above, a placeholder of `[A-Za-z0-9_-]`."""
    lines, entries = _env_example_entries(repo_root)
    assert PASSWORD_NAME in entries, f"env.example does not define {PASSWORD_NAME}"
    index, value = entries[PASSWORD_NAME]
    assert index > 0 and lines[index - 1].strip().startswith("#"), f"no comment line directly above {PASSWORD_NAME}"
    assert re.fullmatch(r"[A-Za-z0-9_-]+", value), (
        f"the {PASSWORD_NAME} placeholder is empty or uses a character other than letters, digits, - and _"
    )


def test_ac4_edge_ac17_new_name_is_both_interpolated_and_in_env_example(example_env_names, interpolated_names):
    """AC4 edge case (epic 001 `test_ac17`): the new name is in `env.example` and interpolated in `compose.yaml`."""
    assert PASSWORD_NAME in interpolated_names, f"compose.yaml does not interpolate {PASSWORD_NAME}"
    assert PASSWORD_NAME in example_env_names, f"env.example does not define {PASSWORD_NAME}"


# ---------------------------------------------------------------- litellm/config.yaml


def test_ac5_aliases_are_haiku_and_nomic_embed_text(proxy_config):
    """AC5: aliases exactly `haiku` and `nomic-embed-text`; `haiku` unchanged; the embedding alias routes to Ollama, no `api_key`."""
    names = sorted(str(e.get("model_name")) for e in _model_entries(proxy_config))
    assert names == ["haiku", "nomic-embed-text"], f"model aliases are {names}"
    haiku = [e for e in _model_entries(proxy_config) if e.get("model_name") == "haiku"]
    assert haiku == [HAIKU_ENTRY], "the haiku entry changed"
    entry = _embedding_entry(proxy_config)
    params = entry.get("litellm_params")
    assert isinstance(params, dict), "nomic-embed-text has no litellm_params mapping"
    assert params.get("model") == "ollama/nomic-embed-text", "nomic-embed-text model is not ollama/nomic-embed-text"
    assert params.get("api_base") == "http://host.docker.internal:11435", (
        "nomic-embed-text api_base is not http://host.docker.internal:11435"
    )
    assert "api_key" not in set(_all_keys(entry)), "the nomic-embed-text entry carries an api_key"


def test_ac5_edge_ac26_embedding_alias_has_no_forbidden_key(proxy_config):
    """AC5 edge case (epic 001 `test_ac26`): the new alias has no key containing `forward`, `system` or `user-agent`."""
    entry = _embedding_entry(proxy_config)
    offending = sorted(
        key
        for key in _all_keys(entry)
        if any(word in key.lower() for word in ("forward", "system", "user-agent", "user_agent"))
    )
    assert offending == [], f"forbidden key names in nomic-embed-text: {offending}"


# ---------------------------------------------------------------- stack suite contract


def test_ac6_stack_vectordb_tests_are_skipped_without_stack_tests(repo_root, tmp_path):
    """AC6: without `STACK_TESTS`, `tests/stack/test_vectordb.py` exits 0, runs nothing, skips the six contract tests."""
    module = repo_root / "tests" / "stack" / "test_vectordb.py"
    assert module.is_file(), "tests/stack/test_vectordb.py does not exist"
    env = {k: v for k, v in os.environ.items() if k != "STACK_TESTS"}
    report = tmp_path / "report.xml"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--junitxml={report}", "tests/stack/test_vectordb.py"],
        check=False,
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, f"pytest exited {result.returncode}"
    assert report.is_file(), "pytest wrote no report"
    outcomes = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        children = {child.tag for child in case}
        if "skipped" in children:
            outcomes[case.get("name")] = "skipped"
        elif children & {"failure", "error"}:
            outcomes[case.get("name")] = "failed"
        else:
            outcomes[case.get("name")] = "ran"
    ran = sorted(name for name, outcome in outcomes.items() if outcome != "skipped")
    assert ran == [], f"tests that ran without STACK_TESTS: {ran}"
    missing = sorted(STACK_VECTORDB_TESTS - {n for n, o in outcomes.items() if o == "skipped"})
    assert missing == [], f"contract tests not reported as skipped: {missing}"
