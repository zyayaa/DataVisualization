"""Tests for item 003/07: a run whose rounds hold many tool calls still ends on approval or after ten reviews.

Each test starts the real entry point, `sys.executable <repo>/src/main.py`, in a child
process with the stand-ins of item 05 (stub `docker`, closed knowledge port, loopback
chat endpoint). The working directory holds one PNG in `./workspace`, so every review
goes to the model: the endpoint tells the Reviewer's requests (system prompt) from the
developer's. The developer answers one `list_workspace_files` call per turn until its
round holds the planned number of tool results, then the summary `done`. No Docker, no
secret, no model. Each test names its criterion (ACn) or edge case (EC).
"""

import http.server
import json
import pathlib
import subprocess
import sys
import threading

import pytest

from test_agent_run import MAIN, MASTER_KEY, STUB_DOCKER, _child_env, _closed_loopback_url, _completion

END_LINE = "[INFO] Maximum visual review attempts reached. Ending process."
REVIEWER_ROLE = "You are a Senior Data Visualization Reviewer"
RUN_TIMEOUT_S = 300
# The smallest valid PNG (1x1); the Reviewer only reads and encodes it.
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010806000000"
    "1f15c4890000000d49444154789c6360000002000154a24f5d0000000049454e44ae426082"
)


def _review(approved: bool, n: int) -> dict:
    verdict = {"approved": approved, "detected_issues": [] if approved else [f"stand-in issue {n}"], "fix_instructions": "none"}
    return _completion({"role": "assistant", "content": json.dumps(verdict)}, "stop")


def _listing(round_no: int, k: int) -> dict:
    call = {"id": f"call_r{round_no}_{k}", "type": "function", "function": {"name": "list_workspace_files", "arguments": "{}"}}
    return _completion({"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls")


SUMMARY = _completion({"role": "assistant", "content": "done"}, "stop")


class _Endpoint(http.server.ThreadingHTTPServer):
    """Chat stand-in. `calls_in_round(n)` is the developer's tool calls in round n; `approve_on` the approving review."""

    def __init__(self, calls_in_round, approve_on: int | None):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.calls_in_round = calls_in_round
        self.approve_on = approve_on
        self.reviews = 0
        self.lock = threading.Lock()

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/v1"


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the test output clean
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
        messages = body.get("messages", []) if isinstance(body, dict) else []
        server = self.server
        if messages and REVIEWER_ROLE in str(messages[0].get("content")):
            with server.lock:
                server.reviews += 1
                n = server.reviews
            payload = _review(n == server.approve_on, n)
        else:
            # The round is 1 + the Reviewer's feedback messages so far; its tool results follow the last human message.
            humans = [i for i, m in enumerate(messages) if m.get("role") == "user"]
            round_no = len(humans)
            done = sum(1 for m in messages[humans[-1] + 1 :] if m.get("role") == "tool") if humans else 0
            payload = _listing(round_no, done + 1) if done < server.calls_in_round(round_no) else SUMMARY
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def _run(tmp_path: pathlib.Path, calls_in_round, approve_on: int | None = None) -> subprocess.CompletedProcess:
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "docker.py").write_text(STUB_DOCKER, encoding="utf-8")
    workdir = tmp_path / "cwd"
    (workdir / "workspace").mkdir(parents=True)
    (workdir / "workspace" / "chart.png").write_bytes(PNG)
    endpoint = _Endpoint(calls_in_round, approve_on)
    threading.Thread(target=endpoint.serve_forever, daemon=True).start()
    env = _child_env(
        stub, LITELLM_MASTER_KEY=MASTER_KEY, LITELLM_BASE_URL=endpoint.base_url, KNOWLEDGE_MCP_URL=_closed_loopback_url()
    )
    try:
        return subprocess.run(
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


def _reviews(stdout: str) -> list[int]:
    """The try numbers of the Reviewer's `[INFO] Sending ... (Try n).` lines, in order."""
    out = []
    for line in stdout.splitlines():
        if line.startswith("[INFO] Sending ") and "(Try " in line:
            out.append(int(line.rsplit("(Try ", 1)[1].rstrip(").")))
    return out


def _assert_ends_after_ten_rejections(result: subprocess.CompletedProcess) -> None:
    output = result.stdout + result.stderr
    assert "GraphRecursionError" not in output, f"the run hit the recursion limit after reviews {_reviews(result.stdout)}"
    assert result.returncode == 0, f"the child run exited {result.returncode}; stderr tail: {result.stderr[-2000:]}"
    lines = result.stdout.splitlines()
    tries = _reviews(result.stdout)
    assert tries == list(range(1, 11)), f"the reviews took place as tries {tries}, expected 1 to 10"
    ends = [i for i, line in enumerate(lines) if line.strip() == END_LINE]
    assert len(ends) == 1, f"{len(ends)} lines read {END_LINE!r}, expected one"
    tenth = max(i for i, line in enumerate(lines) if line.startswith("[INFO] Sending ") and "(Try 10)" in line)
    assert ends[0] > tenth, "the Reviewer's last line comes before the tenth review"


def test_ac1_eight_tool_calls_in_every_rejected_round_still_end_after_ten_reviews(tmp_path):
    """AC1: every review rejected, eight tool calls per round: exit 0, no GraphRecursionError, END_LINE once after the tenth review."""
    _assert_ends_after_ten_rejections(_run(tmp_path, lambda round_no: 8))


def test_ac2_eight_tool_calls_in_every_round_and_approval_on_the_third_review_ends_there(tmp_path):
    """AC2: same run, the Reviewer approves the third review: exit 0, no GraphRecursionError, no fourth review."""
    result = _run(tmp_path, lambda round_no: 8, approve_on=3)
    output = result.stdout + result.stderr
    assert "GraphRecursionError" not in output, f"the run hit the recursion limit after reviews {_reviews(result.stdout)}"
    assert result.returncode == 0, f"the child run exited {result.returncode}; stderr tail: {result.stderr[-2000:]}"
    tries = _reviews(result.stdout)
    assert tries == [1, 2, 3], f"the reviews took place as tries {tries}, expected 1 to 3"
    assert "[INFO] Visual QA approved on try 3." in result.stdout.splitlines(), "the third review's approval is not printed"
    assert END_LINE not in result.stdout, "the run reports the review cap although the third review approved"


def test_edge_a_round_without_tool_calls_still_counts_as_one_review(tmp_path):
    """EC: rounds 1 and 10 make no tool call, the others eight: still ten reviews, then END_LINE once."""
    _assert_ends_after_ten_rejections(_run(tmp_path, lambda round_no: 0 if round_no in (1, 10) else 8))


# EC "without knowledge tools the run still ends after ten reviews" is item 05's AC1:
# tests/test_agent_run.py::test_ac1_dead_server_warns_once_before_the_first_message_and_ends_after_ten_reviews (locked).
# Every run above also has the knowledge server down (a closed port), so none has knowledge tools.
