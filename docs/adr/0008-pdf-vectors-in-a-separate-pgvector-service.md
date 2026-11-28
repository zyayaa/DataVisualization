---
id: 0008
title: PDF vectors in a separate pgvector service
status: proposed
epic: 002
supersedes:
---
## Context
The brief asks for "a pgvector database in the stack". The stack already has one Postgres, `db` (`postgres:16`), which belongs to LiteLLM (ADR 0004): LiteLLM creates and migrates its schema, and the brief requires that its data in `litellm_pgdata` survives the change. The plain `postgres:16` image has no pgvector extension. The brief's External fact "Is there an official pgvector image" gives `pgvector/pgvector` with tags such as `0.8.7-pg16`, at release v0.8.7. The sandbox must not reach the new database; it has `network_mode: none` (ADR 0001), so no network choice here can change that.
## Decision
Add a fifth service, `vectordb`, on `pgvector/pgvector:0.8.7-pg16` (the same Postgres major as `db`), with database and user `knowledge`, password `KNOWLEDGE_DB_PASSWORD` from `.env`, data in a new named volume `knowledge_pgdata` (A6), a `pg_isready` health check, and no published port. `db` and `litellm_pgdata` are not changed.
## Alternative rejected
Swap `db`'s image for `pgvector/pgvector:pg16` and put a second database or schema next to LiteLLM's. It is one service and one secret fewer. It lost because it changes the image under LiteLLM's existing data, which the brief protects; it mixes our tables with a schema that LiteLLM migrates on its own terms; and epic 001's static test pins `db`'s image to `postgres:16`. A pgdata compatibility check between the two images would be needed first, for no gain beyond one container.
## Consequences
- Five containers, one more pinned image, one more secret and one more volume.
- `docker compose down -v` now deletes the embeddings too; they can be rebuilt from `knowledge/pdfs/`, which LiteLLM's records cannot.
- `vectordb` sits on the default Compose network, so `litellm` could reach it; only `knowledge` holds its password.
- Moving the pgvector tag is a deliberate change in `compose.yaml`; the HNSW limit of 2,000 dimensions comes from this release.
