from pathlib import Path
from typing import List

CONFIG_PATH = (
    Path(__file__).resolve().parent.parent.parent.parent / "docker" / "haproxy" / "haproxy.cfg"
)

ALGORITHM_MAP = {
    "round_robin": "roundrobin",
    "weighted_round_robin": "roundrobin",
    "least_connections": "leastconn",
    "random": "random",
}


def render_config(
    algorithm_id: str,
    servers: List,
    health_interval_s: int = 2,
    health_threshold: int = 3,
) -> str:
    if algorithm_id not in ALGORITHM_MAP:
        raise ValueError(f"Unknown algorithm_id: {algorithm_id}")

    balance = ALGORITHM_MAP[algorithm_id]

    lines = [
        "global",
        "    log stdout format raw local0",
        "",
        "defaults",
        "    log     global",
        "    mode    http",
        "    option  httplog",
        "    option  dontlognull",
        "    timeout connect 5s",
        "    timeout client  30s",
        "    timeout server  30s",
        "",
        "frontend http_front",
        "    bind *:8080",
        "    default_backend servers",
        "",
        "backend servers",
        f"    balance {balance}",
        "    option httpchk GET /health",
    ]

    for s in servers:
        sid = getattr(s, "id", None) or s["id"]
        weight = 1
        if algorithm_id == "weighted_round_robin":
            weight = getattr(s, "weight", None) or s.get("weight", 1)
        lines.append(
            f"    server {sid} {sid}:8000 check inter {health_interval_s}s "
            f"fall {health_threshold} rise 1 weight {weight}"
        )

    lines += [
        "",
        "listen stats",
        "    bind *:8404",
        "    mode http",
        "    stats enable",
        "    stats uri /stats",
        "    stats refresh 2s",
        "    stats show-legends",
    ]

    config = "\n".join(lines) + "\n"
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(config, encoding="utf-8")
    return config
