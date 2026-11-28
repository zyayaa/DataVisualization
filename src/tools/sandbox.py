import docker

# The container name is not part of the contract; Compose labels are (ADR 0002).
SANDBOX_LABELS = [
    "com.docker.compose.project=data-visualization-agent",
    "com.docker.compose.service=sandbox",
]
client = docker.from_env()

def sandbox():
    containers = client.containers.list(filters={"label": SANDBOX_LABELS})
    if not containers:
        raise RuntimeError("the sandbox container is not running; start the stack with `docker compose up -d`")
    return containers[0]
