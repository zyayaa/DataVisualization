---
id: 0016
title: Extract PDF text with pypdf
status: proposed
epic: 002
supersedes:
---
## Context
Nothing in the repository reads PDFs. The service must extract text per page, so each chunk keeps its page number (Done-when 2), and must tell a PDF with no text layer apart so it can be skipped (A3); OCR is out of scope. The image is `python:3.15-slim` (ADR 0014), so a library that needs a compiled build for that Python is a risk to the build.
## Decision
Use `pypdf`, a pure-Python library, to open each PDF and extract the text of each page in order. A PDF that raises on open or read, or whose pages give no non-whitespace text, is treated as having no text layer: skipped and logged (ADR 0010).
## Alternative rejected
PyMuPDF. Its extraction is faster and often better with complex layouts. It lost because it ships compiled code, so the image would depend on a build for Python 3.15 on the container's architecture, and its licence terms would need checking before use; the brief needs plain text per page, which pypdf gives.
## Consequences
- No compiled dependency for extraction; it installs anywhere the image builds.
- Extraction is slower on large PDFs, and multi-column layouts may come out in a poor reading order, which lowers search quality for those files.
- Encrypted PDFs that need a password are skipped as unreadable.
