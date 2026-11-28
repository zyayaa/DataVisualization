---
id: 0019
title: The sandbox is found by its Compose labels again
status: accepted      # proposed | accepted | superseded
epic: 002
supersedes: 0018
---
## Context
ADR 0018 recorded what pull request #11 had built: `container_name: sandbox` in `compose.yaml`, with `src/tools/sandbox.py` finding the container by that name. During epic 002 the static tests of epic 001 (ADR 0002, which forbids `container_name`) failed on the epic branch, and the user chose to restore ADR 0002's contract. `compose.yaml` dropped `container_name`, and `src/tools/sandbox.py` now lists containers by the two Compose labels. ADR 0018 then reached `main` in parallel. Shipping epic 002 brought the two together, and the user chose the labels.
## Decision
- `compose.yaml` keeps the top-level `name: data-visualization-agent` (ADR 0002). The `sandbox` service has no `container_name`.
- Host code finds the sandbox by the Compose labels `com.docker.compose.project=data-visualization-agent` and `com.docker.compose.service=sandbox` (`SANDBOX_LABELS` in `src/tools/sandbox.py`). It raises a clear error when no container matches.
- The static test `tests/test_sandbox_files.py::test_ac4_sandbox_has_none_of_the_forbidden_keys` again lists `container_name` as forbidden.
## Alternative rejected
Keep ADR 0018 and the fixed container name `sandbox`. It is one call, `containers.get("sandbox")`, and `docker exec sandbox …` works without the project prefix. It lost because a container name is global on the Docker host, so any other container named `sandbox`, from any project, makes `docker compose up` fail. The label lookup is just as stable and does not collide.
## Consequences
- No container name is reserved on the host.
- `docker exec` needs the generated name, for example `data-visualization-agent-sandbox-1`. Alternatively, use `docker compose exec sandbox …`, which works by service name.
- Two checkouts still share one stack, because the project name is fixed (ADR 0002).
