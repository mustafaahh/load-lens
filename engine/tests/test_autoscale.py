from __future__ import annotations

import pytest

from loadlens.cli import main as cli_main
from loadlens.models import AutoscalePolicy, Scenario, ServerConfig
from loadlens.simulator import Simulation


def _make_servers(count: int, capacity_rps: float = 80.0) -> list[ServerConfig]:
    return [
        ServerConfig(
            id=f"srv-{i + 1:02d}",
            name=f"srv-{i + 1:02d}",
            capacity_rps=capacity_rps,
        )
        for i in range(count)
    ]


def test_autoscale_spike_increases_server_count() -> None:
    scenario = Scenario(
        name="Spike Scale Up",
        servers=_make_servers(5, capacity_rps=80.0),
        pattern="spike",
        pattern_params={
            "base_rate": 200,
            "peak_rate": 540,
            "spike_at_s": 10,
            "spike_len_s": 12,
            "repeat_every_s": 0,
        },
        algorithm="least_connections",
        duration_s=30,
        seed=42,
        autoscale=AutoscalePolicy(
            enabled=True,
            scale_up_util=0.75,
            scale_down_util=0.25,
            cooldown_s=10,
            min_servers=2,
            max_servers=8,
        ),
    )

    results = Simulation(scenario).run()

    server_counts = [len(step.servers) for step in results]
    all_events = [event for step in results for event in step.events]

    assert max(server_counts) > 5
    assert "Auto-scale up: added srv-06" in all_events


def test_autoscale_decreases_after_load_drops_with_draining() -> None:
    scenario = Scenario(
        name="Scale Up Then Down",
        servers=_make_servers(4, capacity_rps=80.0),
        pattern="constant",
        pattern_params={"rate": 380},
        algorithm="round_robin",
        duration_s=45,
        seed=11,
        autoscale=AutoscalePolicy(
            enabled=True,
            scale_up_util=0.75,
            scale_down_util=0.30,
            cooldown_s=5,
            min_servers=2,
            max_servers=8,
        ),
    )

    sim = Simulation(scenario)
    up_results = [sim.step() for _ in range(12)]
    assert len(up_results[-1].servers) > 4

    # Drop offered rate well below scale_down_util; pool must drain and shrink.
    sim.set_pattern("constant", {"rate": 50})
    down_results = [sim.step() for _ in range(25)]

    all_events = [
        event for step in up_results + down_results for event in step.events
    ]
    assert any("Auto-scale down: draining" in evt for evt in all_events)
    assert any("Auto-scale down: removed" in evt for evt in all_events)
    assert len(down_results[-1].servers) < len(up_results[-1].servers)
    assert len(down_results[-1].servers) >= 2


def test_autoscale_draining_server_receives_no_new_requests_until_queue_empties() -> None:
    # Small queue capacity of 20 RPS with constant overload creates a real backlog on srv-03.
    scenario = Scenario(
        name="Drain Backlog",
        servers=[
            ServerConfig(id="srv-01", name="srv-01", capacity_rps=50.0, max_queue_seconds=4.0),
            ServerConfig(id="srv-02", name="srv-02", capacity_rps=50.0, max_queue_seconds=4.0),
        ],
        pattern="constant",
        pattern_params={"rate": 240},
        algorithm="round_robin",
        duration_s=40,
        seed=7,
        autoscale=AutoscalePolicy(
            enabled=True,
            scale_up_util=0.75,
            scale_down_util=0.30,
            cooldown_s=4,
            min_servers=2,
            max_servers=3,
            template=ServerConfig(
                id="tpl",
                name="tpl",
                capacity_rps=20.0,
                weight=1,
                max_queue_seconds=10.0,
            ),
        ),
    )

    sim = Simulation(scenario)
    # Run until srv-03 is added and accumulates >90 items (>4s of backlog).
    srv3_added = False
    for _ in range(15):
        step = sim.step()
        if any(srv.server_id == "srv-03" for srv in step.servers):
            srv3_added = True
        if srv3_added:
            srv3 = next((s for s in step.servers if s.server_id == "srv-03"), None)
            if srv3 is not None and srv3.queue_length > 90:
                break

    assert srv3_added
    # Drop load sharply so scale-down triggers while srv-03 still has backlog.
    sim.set_pattern("constant", {"rate": 10})
    drain_steps = [sim.step() for _ in range(15)]

    draining_step_idx = next(
        i
        for i, step in enumerate(drain_steps)
        if any("draining srv-03" in evt for evt in step.events)
    )
    removal_step_idx = next(
        i
        for i, step in enumerate(drain_steps)
        if any("removed srv-03" in evt for evt in step.events)
    )

    # While draining (before removal), srv-03 gets zero new traffic and drains its queue.
    assert removal_step_idx > draining_step_idx
    for step in drain_steps[draining_step_idx:removal_step_idx]:
        srv3_stat = next(s for s in step.servers if s.server_id == "srv-03")
        assert srv3_stat.traffic_share == 0.0
        assert srv3_stat.queue_length > 0

    # Once removed, srv-03 is no longer in StepResult.servers.
    assert all(
        s.server_id != "srv-03" for s in drain_steps[removal_step_idx].servers
    )


def test_autoscale_cooldown_prevents_rapid_scaling() -> None:
    cooldown_s = 10
    scenario = Scenario(
        name="Cooldown Check",
        servers=_make_servers(2, capacity_rps=60.0),
        pattern="constant",
        pattern_params={"rate": 500},
        algorithm="round_robin",
        duration_s=35,
        seed=3,
        autoscale=AutoscalePolicy(
            enabled=True,
            scale_up_util=0.75,
            scale_down_util=0.20,
            cooldown_s=cooldown_s,
            min_servers=2,
            max_servers=8,
        ),
    )

    results = Simulation(scenario).run()

    scale_times = [
        step.t
        for step in results
        if any(
            evt.startswith("Auto-scale up:") or evt.startswith("Auto-scale down: draining")
            for evt in step.events
        )
    ]

    assert len(scale_times) >= 2
    for prev_t, next_t in zip(scale_times, scale_times[1:]):
        assert next_t - prev_t >= cooldown_s


def test_cli_runs_and_prints_summary(capsys: pytest.CaptureFixture[str]) -> None:
    exit_code = cli_main(
        [
            "--algorithm",
            "least_connections",
            "--pattern",
            "spike",
            "--duration",
            "90",
            "--seed",
            "42",
            "--autoscale",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert "Load Lens Simulation" in captured.out
    assert "Algorithm: least_connections" in captured.out
    assert "Autoscale: on" in captured.out
    assert "Auto-scale up: added srv-06" in captured.out
    assert "Per-Server Breakdown" in captured.out
