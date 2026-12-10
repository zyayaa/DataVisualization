"""Tests for item 003/05: `src/main.py` loads the knowledge tools, runs asynchronously, and survives a dead server.

The run tests start the real entry point, `sys.executable <repo>/src/main.py`, in a
child process from an empty temporary folder, with three stand-ins on loopback only:
a stub `docker` module first on `PYTHONPATH` (`exec_run` answers `stub-listing-<n>`),
a chat endpoint in the OpenAI format that records every request, and a knowledge
port that was opened and closed. No Docker, no secret, no model. The child's
environment is never printed. Each test names its criterion (ACn) or edge case (EC).
"""

import http.server
import json
import os
import pathlib
import re
import select
import socket
import subprocess
import sys
import textwrap
import threading
import xml.etree.ElementTree as ET

import pytest

REPO = pathlib.Path(__file__).resolve().parent.parent
MAIN = REPO / "src" / "main.py"
MASTER_KEY = "sk-test-agent-run-0123456789"
SANDBOX_NAMES = ["execute_command", "list_workspace_files", "save_python_script"]
WARNING_PREFIX = "[WARNING] Knowledge MCP server not reachable"
END_LINE = "[INFO] Maximum visual review attempts reached. Ending process."
NO_PNG = "No png files found, please try again later."
REQUEST_START = "Explore all .parquet files in /workspace folder."
RUN_TIMEOUT_S = 180

STUB_DOCKER = textwrap.dedent(
    '''
    """Stand-in for the `docker` package: one container, `exec_run` answers stub-listing-<n>."""
    import threading

    _lock = threading.Lock()
    _calls = 0


    class _Container:
        def exec_run(self, *args, **kwargs):
            global _calls
            with _lock:
                _calls += 1
                n = _calls
            return (0, f"stub-listing-{n}".encode())

        def put_archive(self, *args, **kwargs):
            return True


    class _Containers:
        def list(self, *args, **kwargs):
            return [_Container()]


    class _Client:
        containers = _Containers()


    def from_env(*args, **kwargs):
        return _Client()
    '''
)


def _completion(message: dict, finish_reason: str) -> dict:
    return {
        "id": "chatcmpl-stand-in",
        "object": "chat.completion",
        "created": 0,
        "model": "haiku",
        "choices": [{"index": 0, "message": message, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


TWO_LISTINGS = _completion(
    {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": f"call_{i}", "type": "function", "function": {"name": "list_workspace_files", "arguments": "{}"}}
            for i in (1, 2)
        ],
    },
    "tool_calls",
)
DONE = _completion({"role": "assistant", "content": "done"}, "stop")


class _ChatEndpoint(http.server.ThreadingHTTPServer):
    """Loopback chat endpoint: records path, Authorization and JSON body of every request."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _ChatHandler)
        self.requests: list[dict] = []
        self.lock = threading.Lock()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/v1"


class _ChatHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the test output clean
        pass

    def _record(self, body) -> int:
        server = self.server
        with server.lock:
            server.requests.append(
                {"method": self.command, "path": self.path, "authorization": self.headers.get("Authorization"), "body": body}
            )
            return len(server.requests)

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        try:
            body = json.loads(raw or b"null")
        except ValueError:
            body = None
        index = self._record(body)
        if self.path != "/v1/chat/completions":
            self.send_response(404)
            self.end_headers()
            return
        chat_calls = sum(1 for r in self.server.requests[:index] if r["path"] == "/v1/chat/completions")
        payload = json.dumps(TWO_LISTINGS if chat_calls == 1 else DONE).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self._record(None)
        self.send_response(404)
        self.end_headers()


def _closed_loopback_url() -> str:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    return f"http://127.0.0.1:{port}/mcp"


def _child_env(stub_dir: pathlib.Path, **settings: str) -> dict:
    """The parent's environment without proxies or the agent's settings, plus `settings` and the stub path."""
    drop = {"LITELLM_MASTER_KEY", "LITELLM_BASE_URL", "KNOWLEDGE_MCP_URL", "REVIEWER_MAX_ROUNDS", "STACK_TESTS", "PYTHONPATH"}
    env = {k: v for k, v in os.environ.items() if k not in drop and "proxy" not in k.lower()}
    env.update(NO_PROXY="*", no_proxy="*", PYTHONIOENCODING="utf-8", PYTHONPATH=str(stub_dir))
    env.update(settings)
    return env


@pytest.fixture(scope="module")
def stub_dir(tmp_path_factory) -> pathlib.Path:
    path = tmp_path_factory.mktemp("stub-docker")
    (path / "docker.py").write_text(STUB_DOCKER, encoding="utf-8")
    return path


@pytest.fixture(scope="module")
def run(stub_dir, tmp_path_factory):
    """One child run of `src/main.py` against the stand-ins; the finished process and the endpoint."""
    endpoint = _ChatEndpoint()
    thread = threading.Thread(target=endpoint.serve_forever, daemon=True)
    thread.start()
    knowledge_url = _closed_loopback_url()
    workdir = tmp_path_factory.mktemp("empty-cwd")
    env = _child_env(
        stub_dir,
        LITELLM_MASTER_KEY=MASTER_KEY,
        LITELLM_BASE_URL=endpoint.base_url,
        KNOWLEDGE_MCP_URL=knowledge_url,
    )
    try:
        result = subprocess.run(
            [sys.executable, str(MAIN)],
            cwd=workdir,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=RUN_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"the child run did not end by itself within {RUN_TIMEOUT_S} s")
    finally:
        endpoint.shutdown()
        endpoint.server_close()
    return {"result": result, "requests": list(endpoint.requests), "knowledge_url": knowledge_url, "base_url": endpoint.base_url}


def _stdout_lines(run) -> list[str]:
    return run["result"].stdout.splitlines()


def _chat_bodies(run) -> list[dict]:
    return [r["body"] for r in run["requests"] if r["path"] == "/v1/chat/completions" and isinstance(r["body"], dict)]


# ---------------------------------------------------------------- the run


def test_ac1_dead_server_warns_once_before_the_first_message_and_ends_after_three_reviews(run):
    """AC1 (003/05 and quick/001): exit 0; one warning line naming the closed URL, before the first message;
    `REVIEWER_MAX_ROUNDS` unset, so the run ends with the Reviewer's line after the default three reviews."""
    result = run["result"]
    assert result.returncode == 0, f"the child run exited {result.returncode}; stderr tail: {result.stderr[-2000:]}"
    lines = _stdout_lines(run)

    warnings = [i for i, line in enumerate(lines) if line.startswith(WARNING_PREFIX)]
    assert len(warnings) == 1, f"{len(warnings)} lines start with {WARNING_PREFIX!r}"
    expected = f"{WARNING_PREFIX} at {run['knowledge_url']} ("
    assert lines[warnings[0]].startswith(expected), f"the warning does not start with {expected!r}: {lines[warnings[0]]!r}"

    first_message = next((i for i, line in enumerate(lines) if REQUEST_START in line), None)
    assert first_message is not None, "the request message is never printed"
    assert warnings[0] < first_message, "the warning comes after the first printed message"

    reviews = [i for i, line in enumerate(lines) if NO_PNG in line]
    assert len(reviews) == 3, f"{len(reviews)} review messages printed, expected three"
    ends = [i for i, line in enumerate(lines) if line.strip() == END_LINE]
    assert len(ends) == 1, f"{len(ends)} lines read {END_LINE!r}"
    # LangGraph runs the Reviewer's `next` (which prints END_LINE) before the step's values are
    # streamed, so the only thing after it is the third review message, printed with its header.
    assert reviews[1] < ends[0] < reviews[2], "the Reviewer's last line is not printed with the third review"
    tail = [line for line in lines[ends[0] + 1 :] if line.strip() and not re.fullmatch(r"=+ .* =+", line.strip())]
    assert tail == [lines[reviews[2]]], f"the output goes on after the third review: {tail}"


def test_ac2_every_model_request_reaches_the_base_url_with_the_key_haiku_and_the_three_sandbox_tools(run):
    """AC2: every request is `POST /v1/chat/completions` at `LITELLM_BASE_URL`, bearer = master key, model haiku, the three tools."""
    requests = run["requests"]
    assert requests, f"the chat endpoint at {run['base_url']} received no request"
    for n, request in enumerate(requests, 1):
        assert request["method"] == "POST" and request["path"] == "/v1/chat/completions", (
            f"request {n} went to {request['method']} {request['path']}"
        )
        assert request["authorization"] == f"Bearer {MASTER_KEY}", f"request {n} does not carry the master key as bearer token"
        body = request["body"]
        assert isinstance(body, dict), f"request {n} has no JSON body"
        assert body.get("model") == "haiku", f"request {n} asks for model {body.get('model')!r}"
        names = [t.get("function", {}).get("name") for t in body.get("tools") or []]
        assert sorted(names) == SANDBOX_NAMES, f"request {n} offers the tools {names}"


def test_ac3_a_turn_with_two_listing_calls_returns_and_prints_both_results(run):
    """AC3: both `list_workspace_files` results go back to the model and each is printed exactly once."""
    bodies = _chat_bodies(run)
    assert len(bodies) >= 2, f"the developer made {len(bodies)} model requests; the tool results never came back"
    tool_results = sorted(
        str(m.get("content")) for m in bodies[1].get("messages", []) if isinstance(m, dict) and m.get("role") == "tool"
    )
    assert tool_results == ["stub-listing-1", "stub-listing-2"], f"the second request carries the tool results {tool_results}"
    stdout = run["result"].stdout
    for text in ("stub-listing-1", "stub-listing-2"):
        assert stdout.count(text) == 1, f"{text!r} is printed {stdout.count(text)} times, expected once"


def test_edge_the_master_key_is_never_printed(run):
    """EC: the master key goes only to the chat client; it appears in neither output stream of the run."""
    result = run["result"]
    assert run["requests"], "the run made no model request, so the key was never used"
    assert MASTER_KEY not in result.stdout, "the master key is printed on standard output"
    assert MASTER_KEY not in result.stderr, "the master key is printed on standard error"


# ---------------------------------------------------------------- importing main

PROBE = textwrap.dedent(
    """
    import inspect, json, sys
    sys.path.insert(0, sys.argv[1])
    print("<<probe-start>>", flush=True)
    import main
    print(json.dumps({
        "is_coroutine_function": inspect.iscoroutinefunction(getattr(main, "main", None)),
        "knowledgeMcpUrl": getattr(main, "knowledgeMcpUrl", None),
        "litellmUrl": getattr(main, "litellmUrl", None),
    }))
    """
)


def _import_main(stub_dir, workdir, **settings) -> tuple[subprocess.CompletedProcess, dict | None]:
    result = subprocess.run(
        [sys.executable, "-c", PROBE, str(REPO / "src")],
        cwd=workdir,
        env=_child_env(stub_dir, **settings),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    lines = result.stdout.splitlines()
    report = json.loads(lines[-1]) if result.returncode == 0 and lines and lines[-1].startswith("{") else None
    return result, report


def test_ac4_importing_main_starts_no_run_and_reads_both_urls_from_the_environment(stub_dir, tmp_path):
    """AC4: the import starts no run, calls no endpoint; `main.main` is a coroutine function; the table's URLs."""
    cases = {
        "both empty": {"KNOWLEDGE_MCP_URL": "", "LITELLM_BASE_URL": ""},
        "both set": {"KNOWLEDGE_MCP_URL": "http://127.0.0.1:9/mcp", "LITELLM_BASE_URL": "http://127.0.0.1:9/v1"},
    }
    table = [  # (row, case, attribute, expected)
        ("KNOWLEDGE_MCP_URL empty", "both empty", "knowledgeMcpUrl", "http://127.0.0.1:8765/mcp"),
        ("LITELLM_BASE_URL empty", "both empty", "litellmUrl", "http://localhost:4000/v1"),
        ("KNOWLEDGE_MCP_URL=http://127.0.0.1:9/mcp", "both set", "knowledgeMcpUrl", "http://127.0.0.1:9/mcp"),
        ("LITELLM_BASE_URL=http://127.0.0.1:9/v1", "both set", "litellmUrl", "http://127.0.0.1:9/v1"),
    ]
    reports = {}
    for case, settings in cases.items():
        result, report = _import_main(stub_dir, tmp_path, LITELLM_MASTER_KEY=MASTER_KEY, **settings)
        assert report is not None, f"[{case}] importing main failed (exit {result.returncode}): {result.stderr[-1500:]}"
        printed = result.stdout.split("<<probe-start>>", 1)[1].splitlines()[1:-1]
        assert [line for line in printed if line.strip()] == [], f"[{case}] the import printed {printed}"
        assert report["is_coroutine_function"] is True, f"[{case}] main.main is not a coroutine function"
        reports[case] = report
    for row, case, attribute, expected in table:
        assert reports[case][attribute] == expected, f"[{row}] main.{attribute} is {reports[case][attribute]!r}, expected {expected!r}"

    # No endpoint is called: both URLs point at listeners that record any connection.
    endpoint = _ChatEndpoint()
    thread = threading.Thread(target=endpoint.serve_forever, daemon=True)
    thread.start()
    with socket.socket() as knowledge:
        knowledge.bind(("127.0.0.1", 0))
        knowledge.listen()
        knowledge_url = f"http://127.0.0.1:{knowledge.getsockname()[1]}/mcp"
        try:
            result, report = _import_main(
                stub_dir, tmp_path, LITELLM_MASTER_KEY=MASTER_KEY, LITELLM_BASE_URL=endpoint.base_url, KNOWLEDGE_MCP_URL=knowledge_url
            )
        finally:
            endpoint.shutdown()
            endpoint.server_close()
        assert report is not None, f"[listening endpoints] importing main failed (exit {result.returncode})"
        assert report["knowledgeMcpUrl"] == knowledge_url and report["litellmUrl"] == endpoint.base_url
        assert select.select([knowledge], [], [], 0)[0] == [], "importing main connected to the knowledge URL"
    assert endpoint.requests == [], f"importing main called the chat endpoint {len(endpoint.requests)} times"


def test_edge_an_empty_master_key_still_raises_at_import(stub_dir, tmp_path):
    """EC: `LITELLM_MASTER_KEY` empty still raises `ValueError` at import, as today."""
    result, report = _import_main(stub_dir, tmp_path, LITELLM_MASTER_KEY="", KNOWLEDGE_MCP_URL="", LITELLM_BASE_URL="")
    assert report is None and result.returncode != 0, "importing main with an empty LITELLM_MASTER_KEY succeeded"
    assert "ValueError" in result.stderr and "LITELLM_MASTER_KEY" in result.stderr, "the import did not raise the ValueError"


# ---------------------------------------------------------------- env.example

ENV_EXAMPLE_LINES = [
    "# Optional: URL of the knowledge MCP server the agent calls. Uncomment to change it.",
    "# KNOWLEDGE_MCP_URL=http://127.0.0.1:8765/mcp",
    "# Optional: URL of the LiteLLM proxy the agent calls. Uncomment to change it.",
    "# LITELLM_BASE_URL=http://localhost:4000/v1",
]
ENV_EXAMPLE_NAMES = {
    "LITELLM_MASTER_KEY",
    "LITELLM_SALT_KEY",
    "UI_USERNAME",
    "UI_PASSWORD",
    "POSTGRES_PASSWORD",
    "ANTHROPIC_API_KEY",
    "KNOWLEDGE_DB_PASSWORD",
    "LITELLM_LENS_SERVICE_TOKEN",
    "LENS_GATEWAY_SECRET",
    "LENS_ADMIN_TOKEN",
    "CLICKHOUSE_PASSWORD",
}


def test_ac5_env_example_holds_the_four_commented_lines_and_no_new_name(repo_root, example_env_names):
    """AC5: the design's four lines, in order and verbatim, each comment directly above its setting; no new name."""
    lines = (repo_root / "env.example").read_text(encoding="utf-8").splitlines()
    positions = []
    for expected in ENV_EXAMPLE_LINES:
        assert lines.count(expected) == 1, f"env.example holds {lines.count(expected)} copies of {expected!r}"
        positions.append(lines.index(expected))
    assert positions == sorted(positions), "the four lines are not in the design's order"
    assert positions[1] == positions[0] + 1, "the comment is not directly above # KNOWLEDGE_MCP_URL=..."
    assert positions[3] == positions[2] + 1, "the comment is not directly above # LITELLM_BASE_URL=..."
    assert example_env_names == ENV_EXAMPLE_NAMES, f"env.example defines {sorted(example_env_names ^ ENV_EXAMPLE_NAMES)} differently"


# ---------------------------------------------------------------- stack suite contract


def test_ac6_stack_agent_knowledge_test_is_skipped_without_stack_tests(repo_root, tmp_path):
    """AC6: without `STACK_TESTS`, `tests/stack/test_agent_knowledge.py` exits 0, runs nothing, skips the contract test."""
    module = repo_root / "tests" / "stack" / "test_agent_knowledge.py"
    assert module.is_file(), "tests/stack/test_agent_knowledge.py does not exist"
    env = {k: v for k, v in os.environ.items() if k != "STACK_TESTS"}
    report = tmp_path / "report.xml"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--junitxml={report}", "tests/stack/test_agent_knowledge.py"],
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
        outcomes[case.get("name")] = "skipped" if "skipped" in children else "ran"
    ran = sorted(name for name, outcome in outcomes.items() if outcome != "skipped")
    assert ran == [], f"tests that ran without STACK_TESTS: {ran}"
    assert outcomes.get("test_agent_run_prints_a_knowledge_search_with_file_and_page") == "skipped", (
        f"the contract test is not reported as skipped: {outcomes}"
    )

