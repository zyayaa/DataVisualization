---
id: 0015
title: Serve MCP on host loopback with a Host check
status: proposed
epic: 002
supersedes:
---
## Context
The brief requires the MCP server to listen on `127.0.0.1` only, over Streamable HTTP, with no authentication, and to be used by a program on the host. Done-when 4 requires a connection from any other address to be refused. The server runs in a container, where `127.0.0.1` is the container's own loopback: a server bound there cannot be reached through a published port. The proxy already solves the same problem with `127.0.0.1:4000:4000`. Epic 001's static test `test_ac7_only_published_port_is_loopback_4000_on_litellm` asserts that this is the only published port in `compose.yaml`.

A loopback publish keeps the LAN out but not a web page open in the user's browser: through DNS rebinding, a page on an attacker's domain can send requests to `127.0.0.1:8765` under its own host name and call `search` on the user's PDFs. The brief's External fact "Does the `mcp` 2.3.0 Streamable HTTP server bound to `0.0.0.0` accept `Host: 127.0.0.1:8765`?" states that the SDK turns its DNS-rebinding protection on (allowed hosts `127.0.0.1:*`, `localhost:*`, `[::1]:*`) only when `transport_security` is `None` and the bind host is a loopback name; bound to `0.0.0.0` with no `transport_security`, it checks no Host header at all. Passing `transport_security` explicitly turns it on whatever the bind address. The user asked for the check to be kept on (`decisions.md`).

The brief's External fact "With DNS-rebinding protection on, how does `mcp` 2.3.0 treat the `Origin` header?" states that a request with no `Origin` passes, a request whose `Origin` does not match `allowed_origins` gets 403, and a wrong `Host` gets 421, checked first. With `allowed_origins` left empty, every request that carries an `Origin` is refused, so explicit settings that name only hosts would lock out every browser client, even one on localhost. The SDK's own loopback default sets `allowed_origins` to `http://127.0.0.1:*`, `http://localhost:*`, `http://[::1]:*`. Asked which origins to allow, the user chose these loopback origins (`decisions.md`).
## Decision
- The MCP server listens on `0.0.0.0:8765` inside the `knowledge` container, at the SDK's Streamable HTTP path `/mcp`. Compose publishes it as `127.0.0.1:8765:8765` and nothing else. Host clients use `http://127.0.0.1:8765/mcp`.
- `server.py` passes `transport_security` explicitly: a `TransportSecuritySettings` with DNS-rebinding protection on and allowed hosts `127.0.0.1:*`, `localhost:*` and `[::1]:*`, and allowed origins `http://127.0.0.1:*`, `http://localhost:*` and `http://[::1]:*`: the same settings the SDK applies by itself on a loopback bind. The SDK rejects, before any tool runs, a request whose `Host` header is not one of these hosts (421) and a request that carries an `Origin` header that is not one of these origins (403). A request with no `Origin`, as a non-browser client sends, passes on the Host check alone.
- The epic 001 test is amended to accept exactly two published ports: `127.0.0.1:4000:4000` on `litellm` and `127.0.0.1:8765:8765` on `knowledge`, each bound to `127.0.0.1`.
## Alternative rejected
- `network_mode: host` on `knowledge`, with the server bound to `127.0.0.1` itself, which would make the listening address literally loopback and get the SDK's protection by default. It lost because the service would leave the Compose network and lose the DNS names `litellm` and `vectordb` it needs, and because how Docker Desktop for macOS maps a container's host network onto the Mac is not among the brief's checked facts, while a loopback publish is already proven by the proxy.
- Relying on the loopback publish alone, with the SDK's default for a `0.0.0.0` bind. It lost because no Host header would be checked, leaving the PDFs open to DNS rebinding from any page the user visits.
- Explicit settings with allowed hosts only and `allowed_origins` left empty. It lost because every request that carries an `Origin` would be refused, so no browser-based MCP client could connect even from localhost, and the user chose to allow the loopback origins.
## Consequences
- The LAN cannot reach the server; only the Mac's loopback can (Done-when 4), as with the proxy.
- A page that reaches the port through DNS rebinding sends its own host name in `Host` and is refused. A page from any other site that calls `http://127.0.0.1:8765/mcp` directly sends its own `Origin` and is refused; a browser client served from a loopback origin works.
- Other containers on the Compose network (`litellm`, `db`, `vectordb`) can open a connection to `knowledge:8765`, but a request with `Host: knowledge:8765` is refused; `sandbox` cannot connect at all. The later epic that connects the agent from inside the stack must add its host name to the allowed hosts in a new decision.
- The allowed hosts and origins are fixed in code, not configuration; changing them means changing `server.py`.
- A locked test from epic 001 changes; that amendment is recorded in this epic's `decisions.md` when the item that adds the port is built.
- Port 8765 must be free on the host.
