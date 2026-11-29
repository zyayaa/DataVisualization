---
id: 003/07
title: A run with knowledge calls still ends on approval or after ten reviews
type: bug
size: XS
risk: low
ui: none
hitl: false
origin: revise        # written from your review of the epic pull request
---
## Context
The epic's "Done when" check D5 failed when the epic was shipped:

> 5. The developer keeps its three sandbox tools, the Reviewer has no knowledge tools, and the review loop still ends on approval or after ten reviews.

The verifier observed, with the knowledge server up:

> After 'Visual Review failed - Try 7/10' it crashed with langgraph.errors.GraphRecursionError: Recursion limit of 100 reached (raised from graph.astream in src/main.py). It never reached ten reviews or an approval.

The user chose to fix this in the epic and keep the cap at ten reviews ("Fix D5 now, rounds later"). Making the number of rounds configurable is left to a later quick change.

The knowledge tool calls add graph steps to every review round, so the fixed `recursion_limit=100` in `src/main.py` runs out before the Reviewer's cap of ten reviews.

## Acceptance criteria
- AC1: Given a child run of `src/main.py` with the stand-ins, where the Reviewer rejects every review and the developer makes eight tool calls before its summary in every round When it finishes Then it exits 0, no `GraphRecursionError` appears in its output, and its output holds the Reviewer's `[INFO] Maximum visual review attempts reached. Ending process.` exactly once after the tenth review  — check: test
- AC2: Given the same run where the Reviewer approves the third review When it finishes Then it exits 0, no `GraphRecursionError` appears, and no fourth review takes place  — check: test
- AC3: Given the whole change When `uv run --with pytest pytest` runs Then it exits 0, with the locked tests of items 01 to 06 unchanged  — check: command

## Edge cases
- A round in which the developer makes no tool call at all still counts as one review and the run still ends after ten.
- Without knowledge tools (server down), the run still ends after ten reviews, as item 05's AC1 asserts.

## Out of scope
- Making the number of review rounds configurable or changing its default of ten (a later quick change).
- A developer that never stops calling tools within a single round: a recursion limit may still stop such a run.
- Any change to the Reviewer's prompt, its judgement or the developer's prompt.

## Technical notes
Interfaces/contracts: `main.main` stays a coroutine function; the graph, its nodes and edges are unchanged. The Reviewer's cap stays ten.
Files expected to change: `src/main.py`
Existing tests expected to change: none
Dependencies to add: none
Docs to update: none

## Manual checks
With the stack up and a PDF ingested, one run of `uv run python src/main.py` ends on approval or after `Try 10/10`, without `GraphRecursionError` (the epic's D5, observed again at ship).

## Human step
