from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Any, Dict

from loadlens.models import Scenario
from loadlens.simulator import Simulation
from loadlens.metrics import summarize

from app.realtest.docker_control import apply_config, stack_status
from app.realtest.loadgen import run_load

router = APIRouter(prefix="/realtest", tags=["realtest"])


class RealTestRequest(BaseModel):
    scenario: Dict[str, Any]
    algorithm: str


@router.get("/status")
def realtest_status():
    return stack_status()


@router.post("/run")
async def realtest_run(body: RealTestRequest):
    status = stack_status()
    if not status.get("running"):
        raise HTTPException(
            status_code=400,
            detail=(
                "Docker stack is not running. Start it with: "
                "cd docker && docker compose up -d"
            ),
        )

    try:
        scenario = Scenario.from_dict(body.scenario)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    if body.algorithm not in ("round_robin", "weighted_round_robin", "least_connections", "random"):
        raise HTTPException(status_code=422, detail="Invalid algorithm")

    if scenario.duration_s > 120:
        scenario.duration_s = 120

    try:
        apply_config(
            body.algorithm,
            scenario.servers,
            scenario.health_interval_s,
            scenario.health_threshold,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"HAProxy config failed: {exc}")

    real = await run_load(scenario, "http://localhost:8080")

    sim = Simulation(scenario)
    steps = sim.run()
    sim_summary = summarize(steps)

    sim_per_server = {
        p["id"]: p["traffic_share"] for p in sim_summary.per_server
    } if isinstance(sim_summary.per_server[0], dict) else {
        p.id: p.traffic_share for p in sim_summary.per_server
    }

    all_servers = set(sim_per_server.keys()) | set(real["per_server"].keys())
    traffic_diffs = []
    for srv in all_servers:
        s = sim_per_server.get(srv, 0.0)
        r = real["per_server"].get(srv, 0.0)
        traffic_diffs.append(abs(s - r) * 100.0)

    avg_traffic_diff = sum(traffic_diffs) / len(traffic_diffs) if traffic_diffs else 0.0

    sim_p95 = sim_summary.p95_ms
    real_p95 = real["p95_ms"]
    p95_rel_diff = abs(sim_p95 - real_p95) / max(real_p95, 1.0) * 100.0

    sim_err = sim_summary.error_rate
    real_err = real["error_rate"]
    err_diff = abs(sim_err - real_err) * 100.0

    accuracy = 100.0 - (avg_traffic_diff + p95_rel_diff + err_diff) / 3.0
    accuracy = max(0.0, min(100.0, accuracy))

    return {
        "simulator": {
            "p95_ms": sim_p95,
            "error_rate": sim_err,
            "per_server": sim_per_server,
        },
        "real": {
            "p95_ms": real_p95,
            "error_rate": real_err,
            "per_server": real["per_server"],
        },
        "comparison": {
            "traffic_share_diff_pct": avg_traffic_diff,
            "p95_rel_diff_pct": p95_rel_diff,
            "error_rate_diff_pct": err_diff,
            "accuracy_score": accuracy,
        },
    }
