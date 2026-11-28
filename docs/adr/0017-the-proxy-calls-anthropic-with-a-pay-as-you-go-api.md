---
id: 0017
title: The proxy calls Anthropic with a pay-as-you-go API key
status: accepted      # proposed | accepted | superseded
epic:
supersedes: 0003      # ADR 0007 lapses with it; see Context
---
## Context
ADR 0003 had the proxy hold the user's Claude subscription token, behind a capability gate (ADR 0007) that could leave the proxy with no Claude model. Epic 001 ran that gate: the probe returned HTTP 429, the user chose not to configure Claude, and the epic shipped with `model_list: []` ("No Claude", epic 001 `decisions.md`).

The agent needs a model to call. Pull request #9 (2026-11-27) gave the proxy one through a pay-as-you-go Anthropic API key instead of the subscription. ADR 0003 forbade exactly that ("No `ANTHROPIC_API_KEY` is defined anywhere"). This record states the decision the code now follows.

ADR 0007 existed only to decide whether ADR 0003's token route could work. With no subscription token in the stack, it has nothing left to decide, so it is superseded by this record too.
## Decision
- `.env` holds `ANTHROPIC_API_KEY`, a key from console.anthropic.com. `env.example` lists it, and `compose.yaml` passes it to `litellm` by name with Compose's `:?` check, as ADR 0005 does for every secret.
- `litellm/config.yaml` defines one alias, `haiku`, mapped to `anthropic/claude-haiku-5-5`, with `api_key: os.environ/ANTHROPIC_API_KEY`.
- The host caller sends only the master key. It never sends an Anthropic credential, and the proxy forwards no client headers.
- No subscription token is stored anywhere, and there is no capability probe.
## Alternative rejected
Keep ADR 0003: hold the subscription token in the proxy and run the probe of ADR 0007 again until Anthropic accepts it. It costs nothing per request. It lost because the only probe was refused, the route depends on behaviour neither Anthropic nor LiteLLM documents for a client that is not Claude Code, and Anthropic's terms say OAuth is meant for its own applications. An API key is the documented way to call the Messages API from a program.
## Consequences
- Every request is billed to the API key's account; nothing caps the spend except the console's own limits.
- The key sits in `.env` and in the `litellm` container's environment, readable by anyone with Docker access on the host.
- Adding a model is one more entry in `litellm/config.yaml` with the same `api_key` reference; it needs no probe.
- Changing the LiteLLM image tag no longer requires re-running ADR 0007's probe.
- The stack is still single-user and bound to loopback (ADR 0001, `127.0.0.1:4000`).
