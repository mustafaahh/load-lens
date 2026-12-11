import subprocess
from pathlib import Path
from typing import List

import httpx

DOCKER_DIR = Path(__file__).resolve().parent.parent.parent.parent / "docker"


def apply_config(
    algorithm_id: str,
    servers: List,
    health_interval_s: int = 2,
    health_threshold: int = 3,
) -> None:
    from app.realtest.haproxy_config import render_config

    render_config(algorithm_id, servers, health_interval_s, health_threshold)

    result = subprocess.run(
        ["docker", "compose", "restart", "haproxy"],
        cwd=str(DOCKER_DIR),
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.returncode != 0:
        raise RuntimeError(
            f"docker compose restart haproxy failed: {result.stderr.strip()}"
        )


def set_server_failure(server_id: str, on_off: bool) -> None:
    try:
        idx = int(server_id.split("-")[-1])
    except (ValueError, IndexError):
        raise ValueError(f"Invalid server id: {server_id}")

    port = 8100 + idx
    action = "fail" if on_off else "restore"
    try:
        httpx.post(f"http://localhost:{port}/admin/{action}", timeout=5.0)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Failed to set failure on {server_id}: {exc}")


def stack_status() -> dict:
    try:
        result = subprocess.run(
            ["docker", "compose", "ps", "--format", "json"],
            cwd=str(DOCKER_DIR),
            capture_output=True,
            text=True,
            timeout=10,
        )
    except FileNotFoundError:
        return {"running": False, "error": "Docker is not installed or not on PATH"}
    except subprocess.TimeoutExpired:
        return {"running": False, "error": "docker compose ps timed out — is Docker Desktop running?"}

    if result.returncode != 0:
        return {"running": False, "error": f"Docker error: {result.stderr.strip()}"}

    return {"running": True, "output": result.stdout}
