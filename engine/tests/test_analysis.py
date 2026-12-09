from __future__ import annotations

import json

import pytest

from loadlens.analysis import (
    CapacityPlan,
    RankedAlgorithm,
    Recommendation,
    SweepPoint,
    breaking_point,
    capacity_plan,
    compare,
    recommend,
    sweep,
)
from loadlens.cli import default_servers
from loadlens.metrics import RunSummary
from loadlens.models import VALID_ALGORITHMS, Scenario, ServerConfig


def _make_scenario(
    *,
    rate: float = 300.0,
    duration_s: int = 20,
    seed: int = 42,
    algorithm: str = "round_robin",
) -> Scenario:
    return Scenario(
        name="Analysis Baseline",
        servers=default_servers(),
        pattern="constant",
        pattern_params={"rate": rate},
        algorithm=algorithm,
        duration_s=duration_s,
        seed=seed,
    )


def test_compare_returns_4_entries_and_preserves_input() -> None:
    scenario = _make_scenario(rate=240.0, duration_s=15, algorithm="least_connections")
    original_snapshot = json.dumps(scenario.to_dict(), sort_keys=True)

    summaries = compare(scenario)

    assert set(summaries.keys()) == set(VALID_ALGORITHMS)
    assert len(summaries) == 4
    for algo_id in VALID_ALGORITHMS:
        summary = summaries[algo_id]
        assert isinstance(summary, RunSummary)
        assert summary.total_requests > 0
        encoded = json.loads(json.dumps(summary.to_dict()))
        assert encoded["total_requests"] == summary.total_requests

    # Re-running with the same seed is deterministic and input was untouched.
    assert compare(scenario) == summaries
    assert json.dumps(scenario.to_dict(), sort_keys=True) == original_snapshot


def test_sweep_p95_increases_with_load_and_caps_display_value() -> None:
    scenario = _make_scenario(rate=100.0, duration_s=10)
    load_levels = [50, 100, 150, 200, 250, 300]

    results = sweep(scenario, load_levels, seconds_per_level=30)

    assert set(results.keys()) == set(VALID_ALGORITHMS)
    rr_points = results["round_robin"]
    assert len(rr_points) == len(load_levels)
    assert all(isinstance(pt, SweepPoint) for pt in rr_points)
    assert [pt.load_rps for pt in rr_points] == [float(x) for x in load_levels]

    # Round Robin display p95 increases monotonically across these loads.
    for prev, curr in zip(rr_points, rr_points[1:]):
        assert prev.p95_ms <= curr.p95_ms
        assert curr.p95_ms <= 1500.0
    assert rr_points[0].p95_ms < rr_points[3].p95_ms < rr_points[-1].p95_ms

    # Saturated point caps p95_ms at 1500 while preserving true_p95_ms.
    saturated = rr_points[-1]
    assert saturated.true_p95_ms > 1500.0
    assert saturated.p95_ms == 1500.0

    # Serialization uses snake_case fields.
    serialized = saturated.to_dict()
    assert set(serialized.keys()) == {
        "load_rps",
        "p95_ms",
        "true_p95_ms",
        "error_rate",
    }

    with pytest.raises(ValueError, match="seconds_per_level"):
        sweep(scenario, [100], seconds_per_level=0)
    with pytest.raises(ValueError, match="load_levels"):
        sweep(scenario, [-10, 100], seconds_per_level=5)


def test_breaking_point_finds_value_for_default_servers() -> None:
    scenario = _make_scenario()
    load_levels = [50, 100, 150, 200, 250, 300, 400, 500]
    sweep_results = sweep(scenario, load_levels, seconds_per_level=30)

    rr_bp = breaking_point(sweep_results["round_robin"])
    wrr_bp = breaking_point(sweep_results["weighted_round_robin"])

    assert rr_bp is not None
    assert rr_bp == 250.0
    assert wrr_bp is not None
    assert wrr_bp > rr_bp

    # Low loads well within capacity do not exceed defaults -> None.
    safe_sweep = sweep(scenario, [40, 80], seconds_per_level=15)
    assert breaking_point(safe_sweep["weighted_round_robin"]) is None
    assert breaking_point([]) is None

    # Dict points and limits above the 1500 ms display cap still work via true_p95_ms.
    high_limit_bp = breaking_point(
        sweep_results["round_robin"],
        p95_limit_ms=1700.0,
        error_limit=1.0,
    )
    assert high_limit_bp is not None
    assert high_limit_bp >= 300.0
    assert (
        breaking_point(
            [
                {"load_rps": 100, "p95_ms": 25.0, "error_rate": 0.0},
                {"load_rps": 200, "p95_ms": 550.0, "error_rate": 0.0},
            ]
        )
        == 200.0
    )


@pytest.mark.parametrize("goal", ["lowest_latency", "fewest_errors", "fairest"])
def test_recommend_returns_valid_algorithm_and_real_reason(goal: str) -> None:
    scenario = _make_scenario(rate=300.0, duration_s=20, seed=42)

    rec = recommend(scenario, goal)

    assert isinstance(rec, Recommendation)
    assert rec.goal == goal
    assert rec.best_algorithm in VALID_ALGORITHMS
    assert len(rec.ranking) == 4
    assert all(isinstance(entry, RankedAlgorithm) for entry in rec.ranking)
    assert [entry.rank for entry in rec.ranking] == [1, 2, 3, 4]
    assert rec.ranking[0].algorithm == rec.best_algorithm
    assert {entry.algorithm for entry in rec.ranking} == set(VALID_ALGORITHMS)

    # On heterogeneous default servers at 300 RPS, weighted_round_robin wins all 3 goals.
    assert rec.best_algorithm == "weighted_round_robin"
    assert len(rec.reason) > 0
    if goal == "lowest_latency":
        assert f"{rec.ranking[0].p95_ms:.1f} ms" in rec.reason
    elif goal == "fewest_errors":
        assert f"{rec.ranking[0].error_rate * 100:.2f}%" in rec.reason
    else:
        assert f"{rec.ranking[0].avg_fairness:.3f}" in rec.reason

    encoded = json.loads(json.dumps(rec.to_dict()))
    assert encoded["best_algorithm"] == rec.best_algorithm


def test_recommend_invalid_goal_raises_value_error() -> None:
    scenario = _make_scenario(duration_s=5)
    with pytest.raises(ValueError, match="goal"):
        recommend(scenario, "highest_throughput")


def test_capacity_plan_calculations_and_explanation() -> None:
    template = ServerConfig(id="tpl", name="Template 80", capacity_rps=80.0)

    plan = capacity_plan(600, template)

    assert isinstance(plan, CapacityPlan)
    assert plan.servers_needed == 11
    assert plan.target_rps == 600.0
    assert plan.server_capacity_rps == 80.0
    assert plan.target_utilization == 0.7
    assert plan.total_capacity_rps == 880.0
    assert "11" in plan.explanation
    assert "80" in plan.explanation
    assert "600" in plan.explanation
    assert plan.explanation.endswith(".")
    assert plan.explanation.count(".") == 1

    # Exact division and floating-point boundary checks.
    assert capacity_plan(56, template, target_utilization=0.7).servers_needed == 1
    assert (
        capacity_plan(
            57,
            ServerConfig(id="t100", name="T100", capacity_rps=100.0),
            target_utilization=0.57,
        ).servers_needed
        == 1
    )
    assert capacity_plan(0, template).servers_needed == 0

    with pytest.raises(ValueError, match="target_rps"):
        capacity_plan(-1, template)
    with pytest.raises(ValueError, match="capacity_rps"):
        capacity_plan(100, ServerConfig(id="zero", name="Zero", capacity_rps=0.0))
    with pytest.raises(ValueError, match="target_utilization"):
        capacity_plan(100, template, target_utilization=0.0)
    with pytest.raises(ValueError, match="target_utilization"):
        capacity_plan(100, template, target_utilization=1.2)
