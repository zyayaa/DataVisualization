---
id: 0018
title: The sandbox has the fixed container name sandbox
status: superseded      # proposed | accepted | superseded
epic:
supersedes: 0002
---
## Context
ADR 0002 fixed the Compose project name and made the pair of Compose labels `com.docker.compose.project=data-visualization-agent` and `com.docker.compose.service=sandbox` the contract for finding the sandbox, rejecting `container_name: sandbox`.

Pull request #11 (2026-11-27), the first code that execs into the sandbox, set `container_name: sandbox` in `compose.yaml` instead, and `src/tools/sandbox.py` finds the container with `client.containers.get("sandbox")`. This record states the decision the code now follows.
## Decision
- `compose.yaml` keeps the top-level `name: data-visualization-agent` from ADR 0002, so volumes and the network keep their `data-visualization-agent_` prefix.
- The `sandbox` service sets `container_name: sandbox`. That name is the contract: host code finds the container by it (`CONTAINER_NAME` in `src/tools/sandbox.py`).
- The Compose labels are still present, but nothing relies on them.
## Alternative rejected
Keep ADR 0002 and look the container up by its two Compose labels. It avoids a name that is global on the Docker host. It lost because the lookup by name is one call, `containers.get("sandbox")`, and the collisions it guards against (another project with a container named `sandbox`, or a second checkout) are already ruled out: the fixed project name means two checkouts share one stack anyway.
## Consequences
- `docker compose up` fails if another container named `sandbox` exists on the host, from any project.
- Two checkouts still cannot run side by side, as under ADR 0002.
- Renaming the service or the container means changing `src/tools/sandbox.py` too.
- Commands such as `docker exec sandbox …` work without the project prefix.
