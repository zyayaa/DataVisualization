---
id: 0013
title: Store 768-dimension vectors under an HNSW index
status: accepted
epic: 002
supersedes:
---
## Context
The brief says the vector size is whatever the model returns and must be 2,000 or less to be indexed with HNSW. The External fact "What vector size does `nomic-embed-text` return on the user's Ollama?" says 768, measured, with no dimension option exposed by Ollama. The External fact "Is there an official pgvector image, and what is the HNSW dimension limit?" says `vector` is indexable up to 2,000 dimensions. An HNSW index needs a column of fixed dimension. The `db` service shows that the repository has no migration tool; LiteLLM migrates its own schema.
## Decision
The `chunks.embedding` column is `vector(768)` with an HNSW index using cosine distance (`vector_cosine_ops`); `search` orders by `<=>`. The service checks that every returned vector has 768 values and fails the document otherwise. `server.py` runs the schema (`CREATE EXTENSION`, two `CREATE TABLE`, one `CREATE INDEX`, all `IF NOT EXISTS`) at every start, retrying until `vectordb` accepts connections. `documents.file_name` is unique; `chunks.document_id` cascades on delete.
## Alternative rejected
Create the table on the first successful embedding, with the dimension taken from that vector. It follows "whatever the model returns" literally and would adapt to another model. It lost because the schema would depend on Ollama being up, which Done-when 5 says it may not be, `list` and `search` would have no table to query until then, and a later model change would still clash with the existing column; vectors from two models cannot be mixed anyway.
## Consequences
- The schema exists from the first start, with or without Ollama.
- Changing the model is a deliberate change: a new record, a new column size, and dropping and re-embedding the chunks.
- No migration tool; a later schema change has to be written as idempotent SQL in the same place, or bring one in.
- Cosine distance is reported as-is in `search`; lower is closer.
