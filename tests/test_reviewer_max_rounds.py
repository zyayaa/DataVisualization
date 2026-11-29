"""Tests for item quick/001: the Reviewer's maximum rounds come from `REVIEWER_MAX_ROUNDS`, default 3.

Each run starts the real entry point, `src/main.py`, in a child process with the stand-ins of
`test_agent_run_long_rounds` (stub `docker`, closed knowledge port, loopback chat endpoint that
records every request body, one PNG in `./workspace`). The developer makes no tool call, so the
runs are short. Each test names its criterion (ACn) or edge case (EC).
"""

import pytest
from test_agent_run_long_rounds import _assert_ends_after_rejections, _run


def NO_CALLS(round_no: int) -> int:
    return 0


def test_ac2_an_empty_value_ends_after_three_reviews_like_unset(tmp_path):
    """AC2: `REVIEWER_MAX_ROUNDS=""`, every review rejected: tries 1 to 3, END_LINE once after the third."""
    _assert_ends_after_rejections(_run(tmp_path, NO_CALLS, REVIEWER_MAX_ROUNDS=""), 3)


def test_ac5_the_first_rejection_is_sent_to_the_developer_as_try_1_of_5(tmp_path):
    """AC5: `REVIEWER_MAX_ROUNDS=5`, first review rejected: the feedback the developer receives starts with `[Visual Review failed - Try 1/5]`."""
    result = _run(tmp_path, NO_CALLS, approve_on=2, REVIEWER_MAX_ROUNDS="5")
    assert result.returncode == 0, f"the child run exited {result.returncode}; stderr tail: {result.stderr[-2000:]}"
    feedback = [
        str(m.get("content"))
        for body in result.bodies
        if isinstance(body, dict)
        for m in body.get("messages", [])
        if m.get("role") == "user" and "Visual Review failed" in str(m.get("content"))
    ]
    assert feedback, "no request to the developer carries the Reviewer's feedback"
    assert all(text.startswith("[Visual Review failed - Try 1/5]") for text in feedback), (
        f"the feedback starts with {sorted({text.splitlines()[0] for text in feedback})}, expected '[Visual Review failed - Try 1/5]'"
    )


@pytest.mark.parametrize("value", ["abc", "0", "-2", "5.0"])
def test_ac6_a_value_that_is_not_a_positive_integer_stops_the_run_before_any_request(tmp_path, value):
    """AC6: `REVIEWER_MAX_ROUNDS` = abc, 0, -2 or 5.0: exit non-zero, no request to the chat endpoint, stderr names the variable and the value."""
    result = _run(tmp_path, NO_CALLS, approve_on=1, REVIEWER_MAX_ROUNDS=value)
    assert result.returncode != 0, f"[{value!r}] the run exited 0"
    assert result.bodies == [], f"[{value!r}] {len(result.bodies)} requests reached the chat endpoint"
    named = [line for line in result.stderr.splitlines() if "REVIEWER_MAX_ROUNDS" in line and value in line]
    assert named, f"[{value!r}] no stderr line names REVIEWER_MAX_ROUNDS and {value!r}; stderr tail: {result.stderr[-1500:]}"


def test_edge_a_cap_of_one_ends_after_one_review(tmp_path):
    """EC: `REVIEWER_MAX_ROUNDS=1` is a positive integer: one review, then END_LINE once."""
    _assert_ends_after_rejections(_run(tmp_path, NO_CALLS, REVIEWER_MAX_ROUNDS="1"), 1)


def test_edge_surrounding_whitespace_is_accepted(tmp_path):
    """EC: `REVIEWER_MAX_ROUNDS=" 5 "` is read as 5: tries 1 to 5, END_LINE once after the fifth."""
    _assert_ends_after_rejections(_run(tmp_path, NO_CALLS, REVIEWER_MAX_ROUNDS=" 5 "), 5)


# EC "the parent's REVIEWER_MAX_ROUNDS is dropped": `test_agent_run._child_env` drops it, so every
# child run here and in test_agent_run(.long_rounds) sees only the value a test sets.
