from __future__ import annotations

import json
from typing import Any

import pytest

from loadlens.models import (
    AutoscalePolicy,
    FailureEvent,
    Scenario,
    ServerConfig,
    ServerStat,
    StepResult,
)


def _make_servers() -> list[ServerConfig]:
    return [
        ServerConfig(
            id="s1",
            name="Server 1",
            capacity_rps=100.0,
            weight=2,
            base_latency_ms=12.5,
            max_queue_seconds=1.5,
        ),
        ServerConfig(id="s2", name="Server 2", capacity_rps=60.0),
    ]


def _make_scenario(**overrides: Any) -> Scenario:
    kwargs: dict[str, Any] = {
        "name": "Baseline Spike",
        "servers": _make_servers(),
        "pattern": "spike",
        "pattern_params": {"base_rps": 50, "peak_rps": 200},
        "algorithm": "weighted_round_robin",
        "duration_s": 60,
        "seed": 42,
        "health_interval_s": 2,
        "health_threshold": 3,
        "sticky_sessions": True,
        "autoscale": AutoscalePolicy(
            enabled=True,
            scale_up_util=0.8,
            scale_down_util=0.25,
            cooldown_s=15,
            min_servers=2,
            max_servers=6,
            template=ServerConfig(
                id="tpl",
                name="Auto Node",
                capacity_rps=80.0,
                weight=2,
            ),
        ),
        "failures": [
            FailureEvent(at_s=10, server_id="s1", kind="slow", factor=0.4),
            FailureEvent(at_s=30, server_id="s1", kind="restore"),
        ],
    }
    kwargs.update(overrides)
    return Scenario(**kwargs)


def test_scenario_round_trip_via_json() -> None:
    original = _make_scenario()
    raw_dict = original.to_dict()
    encoded = json.dumps(raw_dict)
    decoded = json.loads(encoded)
    restored = Scenario.from_dict(decoded)

    assert restored == original
    assert restored.autoscale.template.capacity_rps == 80.0
    assert restored.autoscale.template.weight == 2
    assert restored.failures[0].factor == 0.4
    assert restored.failures[1].factor == 0.5


def test_other_models_round_trip_via_json() -> None:
    server = ServerConfig(id="s1", name="Node 1", capacity_rps=50.0)
    assert ServerConfig.from_dict(json.loads(json.dumps(server.to_dict()))) == server

    policy = AutoscalePolicy(enabled=False)
    assert policy.template.capacity_rps == 80.0
    assert policy.template.weight == 2
    assert AutoscalePolicy.from_dict(json.loads(json.dumps(policy.to_dict()))) == policy

    event = FailureEvent(at_s=5, server_id="s1", kind="down")
    assert FailureEvent.from_dict(json.loads(json.dumps(event.to_dict()))) == event

    stat = ServerStat(
        server_id="s1",
        name="Node 1",
        healthy=True,
        actually_up=True,
        utilization=0.65,
        traffic_share=0.5,
        active_connections=4,
        queue_length=1,
        requests_handled=42,
    )
    assert ServerStat.from_dict(json.loads(json.dumps(stat.to_dict()))) == stat

    step = StepResult(
        t=3,
        offered_rps=120.0,
        served_rps=118.0,
        dropped=2,
        error_rate=2 / 120.0,
        p50_ms=15.2,
        p95_ms=34.8,
        p99_ms=61.0,
        servers=[stat],
        events=["scale_up: added s3"],
        sample_requests=[
            {
                "request_id": "req-1",
                "client_ip": "10.0.0.5",
                "server_id": "s1",
                "latency_ms": 16.4,
            }
        ],
    )
    assert StepResult.from_dict(json.loads(json.dumps(step.to_dict()))) == step


@pytest.mark.parametrize(
    "algorithm",
    ["round_robin", "weighted_round_robin", "least_connections", "random"],
)
def test_scenario_accepts_all_valid_algorithms(algorithm: str) -> None:
    scenario = _make_scenario(algorithm=algorithm)
    assert scenario.algorithm == algorithm


@pytest.mark.parametrize("pattern", ["constant", "ramp", "spike", "wave"])
def test_scenario_accepts_all_valid_patterns(pattern: str) -> None:
    scenario = _make_scenario(pattern=pattern)
    assert scenario.pattern == pattern


def test_scenario_invalid_algorithm_raises_value_error() -> None:
    with pytest.raises(ValueError, match="algorithm"):
        _make_scenario(algorithm="ip_hash")


def test_scenario_invalid_pattern_raises_value_error() -> None:
    with pytest.raises(ValueError, match="pattern"):
        _make_scenario(pattern="burst")


def test_scenario_empty_servers_raises_value_error() -> None:
    with pytest.raises(ValueError, match="at least one server"):
        _make_scenario(servers=[])


def test_scenario_duplicate_server_ids_raises_value_error() -> None:
    duplicate_servers = [
        ServerConfig(id="dup", name="First", capacity_rps=50.0),
        ServerConfig(id="dup", name="Second", capacity_rps=60.0),
    ]
    with pytest.raises(ValueError, match="unique"):
        _make_scenario(servers=duplicate_servers)


@pytest.mark.parametrize("duration_s", [0, -1, -30])
def test_scenario_non_positive_duration_raises_value_error(duration_s: int) -> None:
    with pytest.raises(ValueError, match="duration_s"):
        _make_scenario(duration_s=duration_s)


def test_failure_event_invalid_kind_raises_value_error() -> None:
    with pytest.raises(ValueError, match="kind"):
        FailureEvent(at_s=5, server_id="s1", kind="crash")
