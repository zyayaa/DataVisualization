---
id: 0011
title: Embed via a LiteLLM alias with the master key
status: proposed
epic: 002
supersedes:
---
## Context
The brief requires embeddings to go through the LiteLLM proxy, never straight to Ollama, with the proxy reaching the user's Ollama at `host.docker.internal:11435`, and the model name set in the LiteLLM config (A2). The External facts used here:

- "Can the LiteLLM proxy at v1.108.18 route `/v1/embeddings` to an Ollama server?": yes, through the `ollama` provider with `api_base`.
- "Does `host.docker.internal` resolve inside a container on Docker Desktop for Mac?" and "Can LiteLLM's container reach the user's Ollama": yes; Ollama listens on `0.0.0.0:11435`.
- "Does `nomic-embed-text` expect task prefixes on its inputs?": yes, `search_document:` for documents and `search_query:` for queries.

The proxy accepts callers holding the master key; the host agent already calls it that way. The pinned image tag does not change, so ADR 0007's probe is not re-run.
## Decision
`litellm/config.yaml` gains the alias `nomic-embed-text` with `model: ollama/nomic-embed-text` and `api_base: http://host.docker.internal:11435`. The knowledge service calls `http://litellm:4000/v1/embeddings` over the Compose network with `Authorization: Bearer $LITELLM_MASTER_KEY`, which Compose passes to it by name. It sends one input per request, with the standard library's HTTP client. Each chunk is sent as `search_document: <text>` and each query as `search_query: <text>`; stored text has no prefix.
## Alternative rejected
A LiteLLM virtual key limited to the embedding alias, created in the proxy's database and stored in `.env`. It would keep the master key out of a second container and limit what a leak exposes. It lost because the key has to be created by a person through the UI or API after the first start, so `docker compose up` alone no longer gives a working stack, and on a single-user loopback stack it protects against nothing the master key in `.env` does not already expose.
## Consequences
- No new secret for the proxy; `knowledge` holds the master key and could call any proxy model, including the paid `haiku` alias.
- One request per chunk is slow for large PDFs, but needs no assumption about how the proxy batches inputs for Ollama.
- Each embedding call is recorded in LiteLLM's usage records in `litellm_pgdata`.
- If Ollama, the model or the proxy is missing, embedding fails at request time; ingestion retries (ADR 0010) and `search` returns a tool error.
- Changing the model means a new alias, a new vector size (ADR 0013) and re-embedding.
