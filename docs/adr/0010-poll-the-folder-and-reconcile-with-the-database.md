---
id: 0010
title: Poll the folder and reconcile with the database
status: accepted
epic: 002
supersedes:
---
## Context
PDFs are copied into `knowledge/pdfs/` on the macOS host and must be embedded without a restart (Done-when 1), re-embedded when changed (A4), removed when deleted (A5), not duplicated after a restart (Done-when 3), and picked up later when Ollama was down at the time (Done-when 5).

The brief's External fact "Do changes on the macOS host reach a container's inotify watch through a bind mount" says events arrive but with no `CLOSE_WRITE`, renames as `DELETE` and `CREATE`, `CREATE` repeated, and `DELETE` reported missing in docker/for-mac issue #7246. So an event cannot say when a file is complete, and a missed event would leave stale chunks. The External fact "Do the Python file-watching libraries offer polling" confirms polling is the libraries' own fallback.
## Decision
No file-event library. A loop in the standard library lists the top level of `/pdfs` every five seconds and reconciles it with the `documents` table:

- a `.pdf` whose size and modification time are unchanged since the previous scan is stable; only stable files are hashed (SHA-256) and acted on;
- a stable file whose hash differs from the stored one, or has no row, is extracted, chunked and embedded, then written in one transaction that replaces any old row and its chunks;
- a stored name that is no longer on disk is deleted, with its chunks;
- a file with no extractable text, or that pypdf cannot read, is logged once and not retried until its size, time or hash changes (A3);
- an embedding or database failure rolls the document back and is retried at the next scan.

Size, time and hash per name are kept in memory, so an unchanged file is hashed once per start. The decision of what to do for each name (embed, delete, skip, wait) is a pure function in `core.py`.
## Alternative rejected
`watchfiles` (or `watchdog`) with polling forced, triggering ingestion on each change. It is the standard tool and reacts a little faster. It lost because it is a new dependency that does the same `stat` loop, and the service still needs a full reconcile at start (Done-when 3, deletions while it was stopped) and a retry for documents that failed while Ollama was down (Done-when 5). With the reconcile in place, the events add nothing.
## Consequences
- A new PDF appears in `list` after two scans (about ten seconds) plus the time to embed it.
- Restart-safety, deletion while stopped, and retry after an outage all come from the same loop.
- Every scan `stat`s every file; fine for hundreds of PDFs, not tuned for many thousands.
- A rename re-embeds the file under its new name.
- While Ollama is down, a pending PDF is re-extracted and fails again every five seconds, with one log line per attempt.
