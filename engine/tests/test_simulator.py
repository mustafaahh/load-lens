from __future__ import annotations

import pytest

from loadlens.models import FailureEvent, Scenario, ServerConfig
from loadlens.simulator import Simulation


def _make_equal_servers(count: int = 3, capacity_rps: float = 150.0) -> list[ServerConfig]:
    return [
        ServerConfig(id=f"s{i + 1}", name=f"Server {i + 1}", capacity_rps=capacity_rps)
        for i in range(count)
    ]


def test_simulation_is_deterministic() -> None:
    scenario = Scenario(
        name="Determinism Check",
        servers=_make_equal_servers(3, capacity_rps=100.0),
        pattern="wave",
        pattern_params={"base_rate": 240, "amplitude": 80, "period_s": 20},
        algorithm="random",
        duration_s=25,
        seed=42,
        failures=[
            FailureEvent(at_s=8, server_id="s1", kind="down"),
            FailureEvent(at_s=18, server_id="s1", kind="restore"),
        ],
    )

    run_a = Simulation(scenario).run()
    run_b = Simulation(scenario).run()

    assert len(run_a) == 25
    assert run_a == run_b


def test_equal_servers_low_load_round_robin_equal_shares() -> None:
    scenario = Scenario(
        name="Equal RR",
        servers=_make_equal_servers(3, capacity_rps=150.0),
        pattern="constant",
        pattern_params={"rate": 150},
        algorithm="round_robin",
        duration_s=30,
        seed=7,
    )

    results = Simulation(scenario).run()

    for step in results:
        assert step.error_rate == 0.0
        assert step.dropped == 0
        for stat in step.servers:
            assert stat.traffic_share == pytest.approx(1.0 / 3.0, abs=0.02)

    mean_shares = [
        sum(step.servers[i].traffic_share for step in results) / len(results)
        for i in range(3)
    ]
    for share in mean_shares:
        assert share == pytest.approx(1.0 / 3.0, abs=0.01)


def test_server_down_causes_errors_during_detection_gap_then_recovers() -> None:
    interval = 2
    threshold = 3
    detection_gap = interval * threshold  # 6 seconds

    scenario = Scenario(
        name="Failure Gap",
        servers=_make_equal_servers(3, capacity_rps=150.0),
        pattern="constant",
        pattern_params={"rate": 180},
        algorithm="round_robin",
        duration_s=30,
        seed=11,
        health_interval_s=interval,
        health_threshold=threshold,
        failures=[
            FailureEvent(at_s=10, server_id="s1", kind="down"),
            FailureEvent(at_s=22, server_id="s1", kind="restore"),
        ],
    )

    results = Simulation(scenario).run()

    # Healthy before t=10.
    for step in results[:10]:
        assert step.error_rate == 0.0

    # Errors elevated for exact health_interval_s * health_threshold seconds (t=10..15).
    for step in results[10 : 10 + detection_gap]:
        assert step.error_rate > 0.25
        assert step.servers[0].actually_up is False
        assert step.servers[0].healthy is True

    # Marked unhealthy at t=16; remaining 2 servers handle 180 RPS with zero errors.
    assert any("failure" in evt.lower() for evt in results[16].events)
    for step in results[16:22]:
        assert step.servers[0].healthy is False
        assert step.error_rate == 0.0

    # Restored at t=22; marked healthy after one health_interval_s (t=24).
    assert results[22].servers[0].actually_up is True
    assert results[22].servers[0].healthy is False
    assert results[23].servers[0].healthy is False
    assert results[24].servers[0].healthy is True
    assert any("recovered" in evt.lower() for evt in results[24].events)
    assert results[24].servers[0].traffic_share > 0.25


def test_overload_raises_error_rate() -> None:
    scenario = Scenario(
        name="Overload",
        servers=[
            ServerConfig(
                id="s1",
                name="S1",
                capacity_rps=50.0,
                max_queue_seconds=1.0,
            ),
            ServerConfig(
                id="s2",
                name="S2",
                capacity_rps=50.0,
                max_queue_seconds=1.0,
            ),
        ],
        pattern="constant",
        pattern_params={"rate": 240},
        algorithm="round_robin",
        duration_s=15,
        seed=19,
    )

    results = Simulation(scenario).run()

    steady = results[5:]
    assert all(step.dropped > 0 for step in steady)
    assert all(step.error_rate > 0.45 for step in steady)


def test_least_connections_gives_lower_p95_than_round_robin_with_small_server() -> None:
    servers = [
        ServerConfig(id="big", name="Big Server", capacity_rps=120.0),
        ServerConfig(id="small", name="Small Server", capacity_rps=20.0),
    ]
    base_kwargs = {
        "name": "Heterogeneous",
        "servers": servers,
        "pattern": "constant",
        "pattern_params": {"rate": 60},
        "duration_s": 40,
        "seed": 23,
    }

    rr_results = Simulation(Scenario(algorithm="round_robin", **base_kwargs)).run()
    lc_results = Simulation(Scenario(algorithm="least_connections", **base_kwargs)).run()

    rr_avg_p95 = sum(s.p95_ms for s in rr_results[10:]) / len(rr_results[10:])
    lc_avg_p95 = sum(s.p95_ms for s in lc_results[10:]) / len(lc_results[10:])

    assert lc_avg_p95 < rr_avg_p95 * 0.7


def test_all_servers_down_causes_total_failure() -> None:
    scenario = Scenario(
        name="Total Outage",
        servers=_make_equal_servers(2, capacity_rps=100.0),
        pattern="constant",
        pattern_params={"rate": 100},
        algorithm="round_robin",
        duration_s=10,
        seed=5,
        health_interval_s=1,
        health_threshold=1,
        failures=[
            FailureEvent(at_s=2, server_id="s1", kind="down"),
            FailureEvent(at_s=2, server_id="s2", kind="down"),
        ],
    )

    results = Simulation(scenario).run()

    # After 1s detection gap (t=3 onward), zero healthy servers remain.
    for step in results[3:]:
        assert step.served_rps == 0.0
        assert step.dropped == int(step.offered_rps)
        assert step.error_rate == 1.0
        assert step.p50_ms == 0.0
        assert step.p95_ms == 0.0
        assert step.p99_ms == 0.0


def test_control_methods_and_slow_event() -> None:
    scenario = Scenario(
        name="Live Controls",
        servers=_make_equal_servers(2, capacity_rps=100.0),
        pattern="constant",
        pattern_params={"rate": 100},
        algorithm="round_robin",
        duration_s=20,
        seed=33,
    )
    sim = Simulation(scenario)

    sim.step()
    sim.set_algorithm("least_connections")
    sim.add_server(ServerConfig(id="s3", name="Server 3", capacity_rps=80.0))
    sim.set_pattern("constant", {"rate": 150})
    sim.inject_failure("s1", "slow", factor=0.5)

    step_1 = sim.step()
    assert len(step_1.servers) == 3
    assert len(step_1.sample_requests) <= 5
    assert any("Algorithm changed" in evt for evt in step_1.events)
    assert any("Added server s3" in evt for evt in step_1.events)
    assert any("slowed" in evt for evt in step_1.events)

    sim.remove_server("s3")
    step_2 = sim.step()
    assert len(step_2.servers) == 2
    assert any("Removed server s3" in evt for evt in step_2.events)
