---
id: 002/02
title: The knowledge core chunks page text and decides what to embed, delete or leave
type: feature
size: M
risk: low
ui: none
hitl: false
---
## Context
Adds `knowledge/core.py`, the standard-library-only module that holds the pure logic of the knowledge service. From a PDF's page texts it gives page-bound chunks of at most 1,500 characters; from two folder scans and the stored documents it gives the PDFs to embed and to delete. Unchanged PDFs, unstable files and already-skipped PDFs produce no work, which is what keeps a restart from adding chunks (Done when 3). Later items import it; the root test run loads it by path.
## Acceptance criteria
- AC1: Given `knowledge/core.py` When its imports are read and it is loaded by path Then it imports only standard-library modules and defines `CHUNK_CHARS` 1500, `OVERLAP_CHARS` 150, `EMBEDDING_DIM` 768, `DOCUMENT_PREFIX` `"search_document: "` and `QUERY_PREFIX` `"search_query: "`  — check: test
- AC2: Given page texts When `chunk_pages` is called Then pages stay apart, are numbered from 1, and each page is cleaned on its own (NUL dropped, whitespace runs collapsed to one space, ends stripped; an empty result gives no chunk)  — check: test
  | pages | result |
  | --- | --- |
  | `[]` | `[]` |
  | `["", "  \n\t ", "b"]` | `[(3, "b")]` |
  | `["one", "two"]` | `[(1, "one"), (2, "two")]` |
  | `["a  \n\n b\x00c"]` | `[(1, "a bc")]` |
- AC3: Given one long page When `chunk_pages` is called Then it cuts by the size, overlap and whitespace rules (at most 1,500 characters; each chunk but the last ends at the last space within its 1,500 characters if that leaves it longer than 150 characters, else it is cut hard at 1,500; each later chunk begins with the previous chunk's last 150 characters, left-stripped)  — check: test
  | page | result |
  | --- | --- |
  | 1,500 non-space characters | one chunk |
  | 1,501 non-space characters | two chunks; the first is 1,500 long, the second begins with its last 150 characters |
  | 4,000 characters of words | every chunk at most 1,500 characters, each but the last ends at a word boundary, each later one begins with the previous one's last 150 characters (left-stripped) |
  | one space at position 100, then 2,000 non-space characters | first chunk cut hard at 1,500, not at the space |
  | 1,500 accented or CJK characters | one chunk (characters, not bytes) |
- AC4: Given any page texts When `chunk_pages` is called twice Then both results are equal, no chunk has leading or trailing whitespace, and joining a page's chunks with their overlaps removed gives back its collapsed text up to the single spaces at cut points  — check: test
- AC5: Given a name When `is_pdf_name` is called Then it is True only for a top-level name ending in `.pdf` in any letter case  — check: test
  | name | result |
  | --- | --- |
  | `report.pdf` | True |
  | `REPORT.PDF` | True |
  | `a.Pdf` | True |
  | `report.pdf.txt` | False |
  | `notes.txt` | False |
  | `pdf` | False |
  | `report.pdfx` | False |
- AC6: Given two scans of `(size, mtime_ns)` per name When `stable_names` is called Then it returns exactly the names whose pair is the same in both  — check: test
  | previous, current | result |
  | --- | --- |
  | same name and pair in both | the name |
  | name only in `current` (first seen, or first scan after a start) | not stable |
  | size differs | not stable |
  | time differs | not stable |
  | name only in `previous` | not stable |
- AC7: Given the names on disk, hashes of the stable names, stored hashes and skipped `(name, hash)` pairs When `reconcile` is called Then it returns `(to_embed, to_delete)`, each sorted by name  — check: test
  | state | result |
  | --- | --- |
  | stable, no stored row | embed |
  | stable, stored with the same hash | nothing |
  | stable, stored with another hash | embed |
  | stored, not on disk | delete |
  | on disk but not stable (no hash), stored | neither embed nor delete |
  | on disk but not stable, not stored | nothing |
  | stable with `(name, hash)` in `skipped` | nothing; the same name with another hash gives embed |
  | everything empty | `([], [])` |
- AC8: Given `STACK_TESTS` is unset When `uv run --with pytest pytest` runs Then it exits 0  — check: command
## Edge cases
- A chunk cut at the last space must still be longer than the overlap, or the next chunk would not move forward; the hard-cut case in AC3 guards that.
- Characters are Python string characters, not bytes and not tokens (ADR 0012).
- `reconcile` never deletes a name that is still on disk, even one that is changing size (no hash for it).
- A page that is empty after cleaning gives no chunk, and its number is still counted (AC2).
- `core.py` is loaded by path in the root environment, which may run another Python than the image; it uses nothing newer than the root environment's Python.
- `knowledge/` is not a package; the test loads the file with `importlib` from its path.
## Out of scope
- Reading PDFs, hashing files, scanning the folder, embedding and database writes (`ingest.py`, item 04).
- The Dockerfile, `pyproject.toml`, schema and server (item 03).
- Compose, `.gitignore` and any stack test.
## Technical notes
Interfaces/contracts (standard library only; the rules are the plan's "Chunking rules"):
```python
CHUNK_CHARS = 1500
OVERLAP_CHARS = 150
EMBEDDING_DIM = 768
DOCUMENT_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "

def chunk_pages(pages: Sequence[str]) -> list[tuple[int, str]]  # (1-based page, chunk text), page order then text order
def is_pdf_name(name: str) -> bool
def stable_names(previous: Mapping[str, tuple[int, int]], current: Mapping[str, tuple[int, int]]) -> set[str]
def reconcile(on_disk: Collection[str], hashes: Mapping[str, str], stored: Mapping[str, str],
              skipped: Collection[tuple[str, str]]) -> tuple[list[str], list[str]]  # (to_embed, to_delete), sorted
```
Files expected to change: `knowledge/core.py` (new), `tests/test_knowledge_core.py` (new)
Existing tests expected to change: none
Dependencies to add: none
Docs to update: none
## Manual checks
none

<!-- sdlc:built-from {"slice":"627bc62dddf3"} -->
