from __future__ import annotations

import json

import pytest

from loadlens.metrics import RunSummary, ServerSummary, jain_fairness, percentile, summarize
from loadlens.models import FailureEvent, Scenario, ServerConfig
from loadlens.simulator import Simulation


def test_percentile_hand_calculated_examples() -> None:
    assert percentile([], 50) == 0.0
    assert percentile([], 95) == 0.0
    assert percentile([42.0], 99) == 42.0

    # Unsorted input must not affect result or mutate caller's list.
    sample = [50.0, 10.0, 40.0, 20.0, 30.0]
    assert percentile(sample, 50) == 30.0
    assert percentile(sample, 80) == 40.0
    assert percentile(sample, 95) == 50.0
    assert sample == [50.0, 10.0, 40.0, 20.0, 30.0]

    twenty = list(range(1, 21))
    assert percentile(twenty, 50) == 10.0
    assert percentile(twenty, 95) == 19.0
    assert percentile(twenty, 99) == 20.0


def test_jain_fairness_examples_and_edge_cases() -> None:
    assert jain_fairness([]) == 1.0
    assert jain_fairness([0.0, 0.0, 0.0]) == 1.0
    assert jain_fairness([1.0, 1.0, 1.0, 1.0]) == pytest.approx(1.0)
    assert jain_fairness([1.0, 0.0, 0.0, 0.0]) == pytest.approx(0.25)
    assert jain_fairness([1.0, 1.0, 0.0, 0.0]) == pytest.approx(0.5)


def test_summarize_empty_results() -> None:
    summary = summarize([])

    assert summary == RunSummary(
        total_requests=0,
        total_errors=0,
        error_rate=0.0,
        avg_served_rps=0.0,
        p50_ms=0.0,
        p95_ms=0.0,
        p99_ms=0.0,
        peak_p95_ms=0.0,
        avg_fairness=1.0,
        per_server=[],
        failure_detection_seconds=[],
        sla_violation_seconds=0,
    )
    assert json.loads(json.dumps(summary.to_dict()))["total_requests"] == 0


def test_summarize_short_real_simulation() -> None:
    scenario = Scenario(
        name="Metrics Integration",
        servers=[
            ServerConfig(id="s1", name="S1", capacity_rps=100.0),
            ServerConfig(id="s2", name="S2", capacity_rps=100.0),
            ServerConfig(id="s3", name="S3", capacity_rps=100.0),
        ],
        pattern="constant",
        pattern_params={"rate": 180},
        algorithm="round_robin",
        duration_s=20,
        seed=42,
        health_interval_s=2,
        health_threshold=3,
        failures=[
            FailureEvent(at_s=5, server_id="s1", kind="down"),
            FailureEvent(at_s=15, server_id="s1", kind="restore"),
        ],
    )

    results = Simulation(scenario).run()
    summary = summarize(results, sla_p95_ms=100.0)

    expected_requests = int(sum(step.offered_rps for step in results))
    expected_errors = sum(step.dropped for step in results)
    expected_sla_violations = sum(1 for step in results if step.p95_ms > 100.0)

    assert summary.total_requests == expected_requests
    assert summary.total_errors == expected_errors
    assert summary.error_rate == pytest.approx(expected_errors / expected_requests)
    assert summary.avg_served_rps == pytest.approx(
        sum(step.served_rps for step in results) / len(results)
    )
    assert summary.p50_ms <= summary.p95_ms <= summary.p99_ms
    assert summary.peak_p95_ms == max(step.p95_ms for step in results)
    assert 0.80 <= summary.avg_fairness < 1.0
    assert summary.failure_detection_seconds == [6]
    assert summary.sla_violation_seconds == expected_sla_violations

    assert len(summary.per_server) == 3
    assert all(isinstance(item, ServerSummary) for item in summary.per_server)
    assert [item.id for item in summary.per_server] == ["s1", "s2", "s3"]
    assert sum(item.traffic_share for item in summary.per_server) == pytest.approx(1.0)
    assert sum(item.requests_handled for item in summary.per_server) == int(
        sum(step.served_rps for step in results)
    )

    as_json = json.loads(json.dumps(summary.to_dict()))
    assert as_json["failure_detection_seconds"] == [6]
    assert len(as_json["per_server"]) == 3


def test_summarize_healthy_run_has_near_unit_fairness_and_multiple_detections() -> None:
    healthy_scenario = Scenario(
        name="Healthy Equal",
        servers=[
            ServerConfig(id="s1", name="S1", capacity_rps=100.0),
            ServerConfig(id="s2", name="S2", capacity_rps=100.0),
        ],
        pattern="constant",
        pattern_params={"rate": 100},
        algorithm="round_robin",
        duration_s=10,
        seed=7,
    )
    healthy_summary = summarize(Simulation(healthy_scenario).run(), sla_p95_ms=300.0)
    assert healthy_summary.avg_fairness == pytest.approx(1.0, abs=0.01)
    assert healthy_summary.failure_detection_seconds == []
    assert healthy_summary.sla_violation_seconds == 0

    multi_fail_scenario = Scenario(
        name="Two Failures",
        servers=[
            ServerConfig(id="s1", name="S1", capacity_rps=100.0),
            ServerConfig(id="s2", name="S2", capacity_rps=100.0),
        ],
        pattern="constant",
        pattern_params={"rate": 100},
        algorithm="round_robin",
        duration_s=20,
        seed=7,
        health_interval_s=2,
        health_threshold=2,
        failures=[
            FailureEvent(at_s=2, server_id="s1", kind="down"),
            FailureEvent(at_s=8, server_id="s1", kind="restore"),
            FailureEvent(at_s=12, server_id="s1", kind="down"),
        ],
    )
    multi_summary = summarize(Simulation(multi_fail_scenario).run())
    assert multi_summary.failure_detection_seconds == [4, 4]
