---
id: 0012
title: Page-bound chunks of at most 1,500 characters
status: accepted
epic: 002
supersedes:
---
## Context
`search` must return a chunk with its file name and page (Done-when 2), so a chunk must belong to one page. Each chunk, with its `search_document: ` prefix, must fit the model's input. The brief's External fact "What is the longest input `nomic-embed-text` embeds on the user's Ollama?" says 2,048 tokens, measured, not the 8192 `num_ctx`. The External fact "What does Ollama do with embedding input longer than the model's context window?" says it either truncates or errors, depending on `truncate`; both lose the chunk's meaning or the document. The service has no tokenizer for this model.
## Decision
Split each page's extracted text on its own, never across pages, into chunks of at most 1,500 characters with 150 characters of overlap, cutting at the last whitespace before the limit where there is any. Whitespace runs are collapsed first; empty pages give no chunks. Chunking is a pure function in `core.py`, deterministic for a given text.
## Alternative rejected
Token-based chunks of about 512 tokens counted with the model's tokenizer. It uses the model's input more precisely. It lost because it adds a tokenizer dependency and a tokenizer file that the stack would have to fetch, for a bound that characters already give: a WordPiece tokenizer produces at most about one token per character, so 1,500 characters plus the prefix and special tokens stay well under 2,048 tokens even for unusual text.
## Consequences
- No chunk can exceed the measured limit, so neither truncation nor the length error is reached.
- A sentence that crosses a page break is split between two chunks.
- Short pages give short chunks; dense pages give several. Chunk count per PDF is stable for unchanged content, which Done-when 3 relies on.
- The size is a constant in `core.py`; changing it changes results only for PDFs embedded afterwards.
