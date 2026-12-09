from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.routers.analysis import analysis_cache
from loadlens import analysis as engine_analysis
from loadlens.models import VALID_ALGORITHMS


def _default_scenario_config(client: TestClient) -> dict[str, Any]:
    scenarios = client.get("/scenarios").json()
    default = next(item for item in scenarios if item["name"] == "Default mixed wave")
    return default["config"]


def test_compare_returns_4_summaries_sla_flags_and_caches(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    analysis_cache.clear()
    call_count = 0
    real_compare = engine_analysis.compare

    def _counting_compare(scenario: Any) -> Any:
        nonlocal call_count
        call_count += 1
        return real_compare(scenario)

    monkeypatch.setattr(engine_analysis, "compare", _counting_compare)

    with TestClient(app) as client:
        scenario_cfg = _default_scenario_config(client)

        resp1 = client.post(
            "/analysis/compare",
            json={"scenario": scenario_cfg, "sla_p95_ms": 100.0},
        )
        assert resp1.status_code == 200
        body = resp1.json()
        assert body["sla_p95_ms"] == 100.0
        assert set(body["results"].keys()) == set(VALID_ALGORITHMS)
        for algo_id in VALID_ALGORITHMS:
            entry = body["results"][algo_id]
            assert entry["summary"]["total_requests"] > 0
            expected_pass = entry["summary"]["p95_ms"] <= 100.0
            assert entry["sla_passed"] is expected_pass

        # Repeating exact same request hits cache without re-running engine.
        resp2 = client.post(
            "/analysis/compare",
            json={"sla_p95_ms": 100.0, "scenario": scenario_cfg},
        )
        assert resp2.status_code == 200
        assert resp2.json() == body
        assert call_count == 1

        # Also accepts flat scenario body directly.
        flat_resp = client.post("/analysis/compare", json=scenario_cfg)
        assert flat_resp.status_code == 200
        assert set(flat_resp.json()["results"].keys()) == set(VALID_ALGORITHMS)


def test_sweep_returns_points_and_breaking_points_and_rejects_oversized() -> None:
    analysis_cache.clear()
    with TestClient(app) as client:
        scenario_cfg = _default_scenario_config(client)

        resp = client.post(
            "/analysis/sweep",
            json={
                "scenario": scenario_cfg,
                "min_load": 50,
                "max_load": 400,
                "step": 50,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["load_levels"] == [50.0, 100.0, 150.0, 200.0, 250.0, 300.0, 350.0, 400.0]
        assert set(data["results"].keys()) == set(VALID_ALGORITHMS)
        for algo_id in VALID_ALGORITHMS:
            algo_res = data["results"][algo_id]
            assert len(algo_res["points"]) == 8
        assert data["results"]["round_robin"]["breaking_point_rps"] == 250.0

        # 26 levels (>25 max) must be rejected cleanly with HTTP 422.
        oversized = client.post(
            "/analysis/sweep",
            json={
                "scenario": scenario_cfg,
                "min_load": 10,
                "max_load": 260,
                "step": 10,
            },
        )
        assert oversized.status_code == 422
        assert "25" in oversized.text

        # Invalid step or inverted range also rejected cleanly.
        bad_step = client.post(
            "/analysis/sweep",
            json={
                "scenario": scenario_cfg,
                "min_load": 50,
                "max_load": 200,
                "step": 0,
            },
        )
        assert bad_step.status_code == 422


def test_recommend_returns_valid_recommendation_for_default_scenario() -> None:
    analysis_cache.clear()
    with TestClient(app) as client:
        scenario_cfg = _default_scenario_config(client)

        for goal in ("lowest_latency", "fewest_errors", "fairest"):
            resp = client.post(
                "/analysis/recommend",
                json={"scenario": scenario_cfg, "goal": goal},
            )
            assert resp.status_code == 200
            rec = resp.json()
            assert rec["goal"] == goal
            assert rec["best_algorithm"] in VALID_ALGORITHMS
            assert len(rec["ranking"]) == 4
            assert len(rec["reason"]) > 0

        bad_goal = client.post(
            "/analysis/recommend",
            json={"scenario": scenario_cfg, "goal": "cheapest"},
        )
        assert bad_goal.status_code == 422
        assert "Invalid goal" in bad_goal.text


def test_capacity_endpoint_with_default_and_custom_template() -> None:
    analysis_cache.clear()
    with TestClient(app) as client:
        # Default template has 80 RPS -> ceil(600 / (80 * 0.7)) == 11.
        default_resp = client.post("/analysis/capacity", json={"target_rps": 600})
        assert default_resp.status_code == 200
        plan = default_resp.json()
        assert plan["servers_needed"] == 11
        assert plan["server_capacity_rps"] == 80.0
        assert "11" in plan["explanation"]

        # Custom template: ceil(600 / (100 * 0.7)) == 9.
        custom_resp = client.post(
            "/analysis/capacity",
            json={
                "target_rps": 600,
                "template": {
                    "id": "custom",
                    "name": "Custom 100",
                    "capacity_rps": 100.0,
                },
            },
        )
        assert custom_resp.status_code == 200
        assert custom_resp.json()["servers_needed"] == 9

        bad_resp = client.post("/analysis/capacity", json={"target_rps": -50})
        assert bad_resp.status_code == 422
