---
id: quick/001
title: The Reviewer's maximum rounds come from REVIEWER_MAX_ROUNDS, default 3
type: feature
size: S
risk: low
ui: none
hitl: false
---
## Context
The Reviewer stops after a fixed ten visual reviews (`self.__max_reviews = 10` in `src/agents/reviewer.py`). Ten paid review rounds is too many by default and cannot be changed without editing code. The cap comes from the optional environment variable `REVIEWER_MAX_ROUNDS` instead, default 3, read on the host like `KNOWLEDGE_MCP_URL` and `LITELLM_BASE_URL` (also from `.env` through `python-dotenv`). A value that is not a positive integer stops the run at startup, as a missing `LITELLM_MASTER_KEY` already does. The graph's fixed recursion limit drops from 1000 to 500, which still leaves room for five rounds of 40 tool calls.

## Acceptance criteria
- AC1: Given `REVIEWER_MAX_ROUNDS` is not set and every review is rejected, When `src/main.py` runs, Then it exits 0 after exactly three reviews, and the line `[INFO] Maximum visual review attempts reached. Ending process.` is printed once, with the third review  — check: test
- AC2: Given `REVIEWER_MAX_ROUNDS=""` (empty) and every review is rejected, When `src/main.py` runs, Then it ends after exactly three reviews, the same as when it is unset  — check: test
- AC3: Given `REVIEWER_MAX_ROUNDS=5`, every review rejected and 40 developer tool calls in every round, When `src/main.py` runs, Then it exits 0 with no `GraphRecursionError`, the reviews are tries 1 to 5, and the end line is printed once, after the fifth review  — check: test
- AC4: Given `REVIEWER_MAX_ROUNDS=5`, 40 tool calls per round and a Reviewer that approves the third review, When `src/main.py` runs, Then it exits 0 after tries 1 to 3, prints `[INFO] Visual QA approved on try 3.`, and does not print the end line  — check: test
- AC5: Given `REVIEWER_MAX_ROUNDS=5` and a rejected first review, When the Reviewer sends its feedback to the developer, Then the message starts with `[Visual Review failed - Try 1/5]`  — check: test
- AC6: Given `REVIEWER_MAX_ROUNDS` is `abc`, `0`, `-2` or `5.0`, When `src/main.py` runs, Then it exits non-zero before any request reaches the chat endpoint, and stderr names `REVIEWER_MAX_ROUNDS` and the value it was given  — check: test
- AC7: Given the change is applied, When `grep -n "recursion_limit=500" src/main.py` runs, Then it prints one line  — check: command

## Edge cases
- `REVIEWER_MAX_ROUNDS=1`: one review, then the end line (it is a positive integer).
- Surrounding whitespace (` 5 `) is accepted as 5, because Python's `int()` accepts it.
- A rejected round with no tool calls still counts as one review: with `REVIEWER_MAX_ROUNDS=5`, rounds 1 and 5 make no tool call and the others make 40, and the run still ends after five reviews with the end line once (replaces the current ten-round edge test).
- A very large cap (for example 100) is accepted. The run can then reach the fixed recursion limit of 500. That is a known limit, recorded in the `shortcut:` comment, and is not checked here.
- The test helpers' parent environment may contain `REVIEWER_MAX_ROUNDS`. The child runs drop it, so the default-3 test does not depend on the developer's shell.

## Out of scope
- Scaling `recursion_limit` with the cap. It stays a fixed value (500), and only the `shortcut:` comment is updated.
- The Reviewer's prompt, its approval rules, the message wording other than the `n/<cap>` number, and the end line text.
- Any other setting moving to the environment (model name, request text, workspace path).
- The stack tests in `tests/stack/`.

## Technical notes
Interfaces/contracts: `Reviewer(llm: BaseChatModel, max_reviews: int = 3)`. `src/main.py` reads `os.getenv("REVIEWER_MAX_ROUNDS")`: unset or empty means 3; otherwise `int(value)` must succeed and be >= 1, or it raises `ValueError` naming the variable and the value, at import time like the `LITELLM_MASTER_KEY` check. `RunnableConfig(recursion_limit=500)`, with the `shortcut:` comment rewritten for 500 and a configurable cap.
Files expected to change: src/agents/reviewer.py, src/main.py, tests/test_agent_run.py, tests/test_agent_run_long_rounds.py, a new test file under tests/ for AC2, AC5 and AC6 (or those tests added to the existing files), env.example, README.md, CLAUDE.md, docs/architecture.md
Existing tests expected to change: tests/test_agent_run.py, because AC1 counts ten reviews and must expect the default of three, and `_child_env` must drop `REVIEWER_MAX_ROUNDS` from the parent environment. tests/test_agent_run_long_rounds.py, because its three tests expect ten reviews with 8 calls per round; they pin `REVIEWER_MAX_ROUNDS=5` and use 40 calls per round (AC3, AC4 and the no-tool-call edge case, which uses rounds 1 and 5).
Dependencies to add: none
Docs to update: env.example (commented optional `REVIEWER_MAX_ROUNDS=3`), README.md (third optional variable under "Running the agent"), CLAUDE.md (Run line's optional env list), docs/architecture.md ("ten reviews" becomes "`REVIEWER_MAX_ROUNDS` reviews, default three")

## Manual checks
none

## Human step
