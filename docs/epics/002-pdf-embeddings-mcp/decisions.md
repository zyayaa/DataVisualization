# Decisions: PDF embeddings in pgvector, served over MCP

<!-- Append-only. Newest entry last. One "## YYYY-MM-DD · kind" heading per entry; kind is one of steering, replan, block-answer, follow-up, test-amendment, retro. steering is a decision you made before the spec merged; replan is a change to a merged spec. Cite a brief assumption by its id, as in A5. -->

## 2026-11-28 · steering

The MCP server keeps the Host-header check (DNS-rebinding protection) on, although it listens on 0.0.0.0 inside the container: "Yes, add the Host-header check to ADR 0015." The drift between the code and ADR 0002, ADR 0003 and docs/architecture.md is fixed separately on main, not in this epic.

## 2026-11-28 · steering

The MCP server's Host-header check also allows the loopback origins: `allowed_origins` is `http://127.0.0.1:*`, `http://localhost:*` and `http://[::1]:*`, the same as the SDK's own loopback default, so a browser-based MCP client on localhost works and pages from any other site are refused. The user chose "Loopback origins" over refusing every request that carries an `Origin` header (ADR 0015).

## 2026-11-28 · steering

Generated lock files (`knowledge/uv.lock`) do not count against the 400-line size ceiling, so slices 03 and 04 stay as planned. Slice 02 (the standard-library knowledge core) stays a slice of its own rather than being folded into slice 04: "go, keep slice 02, lock files don't count."

## 2026-11-28 · replan

Item 04 now also amends two of item 03's locked tests in `tests/test_knowledge_service_files.py`: `test_ac1_pyproject_and_lock_declare_mcp_2_and_psycopg` and `test_ac1_edge_lock_is_generated_for_this_project_and_root_untouched`. Both expect the runtime dependencies to be exactly `mcp`, `psycopg` and `pypdf`.
Why: item 03 pinned the dependencies to exactly `mcp` and `psycopg`, item 04 adds `pypdf` (ADR 0016), and the plan did not declare this amendment. Without it, item 04's AC1 and AC4 cannot both pass, and `sdlc-check-locks` refuses the change. The user's answer was "yes, amend them to mcp, psycopg and pypdf".
Rejected: putting `pypdf` in an optional or dev group to slip past the item 03 tests, because it would hide a runtime dependency. Also rejected: loosening item 03's tests to "at least" these packages, because that weakens a check the user did not ask to weaken.
