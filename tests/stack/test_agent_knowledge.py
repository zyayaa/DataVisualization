"""Live run of the agent against the stack. Only a person runs it: STACK_TESTS=1."""

import os
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("STACK_TESTS") != "1", reason="stack suite: set STACK_TESTS=1"
)

SENTENCE = "Zebras of the Quarzite plateau hum seventeen violet lullabies at dusk."


def test_agent_run_prints_a_knowledge_search_with_file_and_page(mcp, drop_pdf, repo_root):
    name = drop_pdf(["First page about nothing in particular.", SENTENCE])
    deadline = time.monotonic() + 120
    listed = False
    while time.monotonic() < deadline and not listed:
        is_error, value = mcp.call("list", {})
        assert not is_error
        listed = name in str(value)
        time.sleep(3)
    assert listed, "the PDF never showed up in `list`"

    result = subprocess.run(
        [sys.executable, "src/main.py"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        timeout=45 * 60,
    )
    output = result.stdout + result.stderr
    print(output)
    assert result.returncode == 0
    assert not any(line.startswith("[WARNING] Knowledge MCP server not reachable") for line in output.splitlines())
    assert "search" in output and "Name: search" in output
    assert '"file_name"' in output and '"page"' in output
