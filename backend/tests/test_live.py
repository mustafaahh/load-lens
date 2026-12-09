from __future__ import annotations

import tempfile
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import build_engine, create_tables, get_db
from app.main import app
from app.models import ServerStatModel
from app.seed import seed_default_scenarios


def _setup_isolated_db() -> tuple[sessionmaker[Session], Any, tempfile.TemporaryDirectory[str]]:
    tmpdir = tempfile.TemporaryDirectory()
    db_path = Path(tmpdir.name) / "live_test.db"
    test_engine = build_engine(f"sqlite:///{db_path.as_posix()}")
    create_tables(test_engine)
    TestingSession = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    with TestingSession() as session:
        seed_default_scenarios(session)

    def _override_get_db() -> Iterator[Session]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return TestingSession, test_engine, tmpdir


def _inline_scenario(duration_s: int = 30) -> dict[str, Any]:
    return {
        "name": "Live Stream Test",
        "servers": [
            {"id": "srv-01", "name": "srv-01", "capacity_rps": 120.0, "weight": 3},
            {"id": "srv-02", "name": "srv-02", "capacity_rps": 100.0, "weight": 2},
            {"id": "srv-03", "name": "srv-03", "capacity_rps": 80.0, "weight": 1},
        ],
        "pattern": "constant",
        "pattern_params": {"rate": 180},
        "algorithm": "least_connections",
        "duration_s": duration_s,
        "seed": 42,
    }


def _next_tick(ws: Any) -> dict[str, Any]:
    while True:
        msg = ws.receive_json()
        if msg.get("type") == "tick":
            return msg


def test_websocket_missing_run_returns_error() -> None:
    _session_cls, test_engine, tmpdir = _setup_isolated_db()
    try:
        with TestClient(app) as client:
            with client.websocket_connect("/ws/runs/99999") as ws:
                msg = ws.receive_json()
                assert msg["type"] == "error"
                assert "not found" in msg["message"].lower()
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()
        tmpdir.cleanup()


def test_websocket_ticks_pause_inject_failure_controls_and_stop() -> None:
    session_cls, test_engine, tmpdir = _setup_isolated_db()
    try:
        with TestClient(app) as client:
            create_resp = client.post("/runs", json={"config": _inline_scenario(30)})
            assert create_resp.status_code == 201
            run_id = create_resp.json()["id"]

            with (
                client.websocket_connect(f"/ws/runs/{run_id}") as ws,
                ThreadPoolExecutor(max_workers=1) as pool,
            ):
                # Speed up to 4x (0.25s per tick) so pause and multi-tick assertions run quickly.
                ws.send_json({"action": "set_speed", "value": 4})

                ticks = [ws.receive_json() for _ in range(3)]
                assert [tick["t"] for tick in ticks] == [0, 1, 2]
                for tick in ticks:
                    assert tick["type"] == "tick"
                    assert tick["state"] == "running"
                    assert tick["algorithm"] == "least_connections"
                    assert len(tick["servers"]) == 3
                    assert {
                        "server_id",
                        "name",
                        "healthy",
                        "actually_up",
                        "utilization",
                        "traffic_share",
                        "active_connections",
                        "queue_length",
                        "requests_handled",
                    } <= set(tick["servers"][0].keys())
                    assert isinstance(tick["sample_requests"], list)
                    assert isinstance(tick["events"], list)

                # Pause and confirm no tick arrives within 0.6s (>2 tick intervals at 4x).
                ws.send_json({"action": "pause"})
                pending = pool.submit(ws.receive_json)
                try:
                    pending.result(timeout=0.6)
                    raise AssertionError("Expected no tick while paused")
                except FuturesTimeoutError:
                    pass

                paused_run = client.get(f"/runs/{run_id}").json()
                assert paused_run["status"] == "paused"

                # Inject failure while paused, then resume and verify event appears on next tick.
                ws.send_json({"action": "inject_failure", "server_id": "srv-01"})
                ws.send_json({"action": "resume"})

                resumed_tick = pending.result(timeout=2.0)
                assert resumed_tick["type"] == "tick"
                assert resumed_tick["t"] == 3
                assert any("srv-01 went down" in evt for evt in resumed_tick["events"])

                # Invalid control actions return {type: error, message}.
                ws.send_json({"action": "set_speed", "value": 99})
                err1 = ws.receive_json()
                assert err1["type"] == "error"

                ws.send_json({"action": "unknown_action"})
                err2 = ws.receive_json()
                assert err2["type"] == "error"

                ws.send_text("not-valid-json")
                err3 = ws.receive_json()
                assert err3["type"] == "error"

                # Test live controls: restore, set_algorithm, add_server, set_pattern.
                ws.send_json({"action": "restore", "server_id": "srv-01"})
                ws.send_json({"action": "set_algorithm", "value": "round_robin"})
                ws.send_json({"action": "add_server", "capacity_rps": 90.0, "weight": 2})
                ws.send_json(
                    {
                        "action": "set_pattern",
                        "pattern": "constant",
                        "params": {"rate": 150},
                    }
                )

                control_tick = _next_tick(ws)
                assert control_tick["algorithm"] == "round_robin"
                assert len(control_tick["servers"]) == 4
                joined_events = " | ".join(control_tick["events"])
                assert "srv-01 restored" in joined_events
                assert "Algorithm changed to round_robin" in joined_events
                assert "Added server" in joined_events
                assert "Traffic pattern changed to constant" in joined_events

                # Test reset restarts simulation cleanly at t=0.
                ws.send_json({"action": "pause"})
                ws.send_json({"action": "reset"})
                ws.send_json({"action": "resume"})
                reset_tick = _next_tick(ws)
                # After reset there may be at most 1 tick from before pause if simultaneous,
                # so read until t == 0 appears.
                while reset_tick["t"] != 0:
                    reset_tick = _next_tick(ws)
                assert reset_tick["t"] == 0

                # Stop run and verify summary & batched DB persistence.
                ws.send_json({"action": "stop"})

            finished = client.get(f"/runs/{run_id}").json()
            assert finished["status"] == "finished"
            assert finished["summary"] is not None
            assert finished["summary"]["total_requests"] > 0

            metrics_rows = client.get(f"/runs/{run_id}/metrics").json()
            assert len(metrics_rows) >= 1
            events_rows = client.get(f"/runs/{run_id}/events").json()
            assert isinstance(events_rows, list)

            with session_cls() as session:
                stat_rows = session.scalars(
                    select(ServerStatModel).where(ServerStatModel.run_id == run_id)
                ).all()
                assert len(stat_rows) >= 3
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()
        tmpdir.cleanup()


def test_websocket_completes_at_duration_s_and_persists_batches() -> None:
    session_cls, test_engine, tmpdir = _setup_isolated_db()
    try:
        with TestClient(app) as client:
            # 6 ticks triggers a 5-tick batch flush plus final 1-tick flush.
            create_resp = client.post("/runs", json={"config": _inline_scenario(6)})
            assert create_resp.status_code == 201
            run_id = create_resp.json()["id"]

            received: list[dict[str, Any]] = []
            with client.websocket_connect(f"/ws/runs/{run_id}") as ws:
                ws.send_json({"action": "set_speed", "value": 4})
                for _ in range(6):
                    received.append(_next_tick(ws))

            assert [tick["t"] for tick in received] == [0, 1, 2, 3, 4, 5]
            assert [tick["state"] for tick in received[:-1]] == ["running"] * 5
            assert received[-1]["state"] == "finished"

            run_data = client.get(f"/runs/{run_id}").json()
            assert run_data["status"] == "finished"
            assert run_data["summary"] is not None
            assert run_data["summary"]["total_requests"] > 0

            metrics_rows = client.get(f"/runs/{run_id}/metrics").json()
            assert [row["t"] for row in metrics_rows] == [0, 1, 2, 3, 4, 5]

            with session_cls() as session:
                stat_rows = session.scalars(
                    select(ServerStatModel).where(ServerStatModel.run_id == run_id)
                ).all()
                assert len(stat_rows) == 6 * 3
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()
        tmpdir.cleanup()
