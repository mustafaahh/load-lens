from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db import build_engine, create_tables, get_db
from app.main import app
from app.models import EventModel, MetricModel
from app.seed import seed_default_scenarios


def _valid_scenario_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "name": "Custom API Test",
        "servers": [
            {"id": "s1", "name": "Server 1", "capacity_rps": 100.0, "weight": 2},
            {"id": "s2", "name": "Server 2", "capacity_rps": 80.0, "weight": 1},
        ],
        "pattern": "constant",
        "pattern_params": {"rate": 140},
        "algorithm": "round_robin",
        "duration_s": 30,
        "seed": 42,
    }
    payload.update(overrides)
    return payload


def _isolated_client() -> tuple[TestClient, sessionmaker[Session], Any, tempfile.TemporaryDirectory[str]]:
    tmpdir = tempfile.TemporaryDirectory()
    db_path = Path(tmpdir.name) / "isolated.db"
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
    return TestClient(app), TestingSession, test_engine, tmpdir


def test_startup_seeds_three_default_scenarios() -> None:
    app.dependency_overrides.clear()
    with TestClient(app) as client:
        resp = client.get("/scenarios")
        assert resp.status_code == 200
        items = resp.json()

    assert len(items) == 3
    by_name = {item["name"]: item for item in items}
    assert set(by_name.keys()) == {
        "Default mixed wave",
        "Black Friday spike",
        "Server failure drill",
    }

    wave = by_name["Default mixed wave"]["config"]
    assert len(wave["servers"]) == 5
    assert wave["pattern"] == "wave"
    assert wave["algorithm"] == "least_connections"

    spike = by_name["Black Friday spike"]["config"]
    assert spike["pattern"] == "spike"
    assert spike["autoscale"]["enabled"] is True

    drill = by_name["Server failure drill"]["config"]
    assert drill["pattern"] == "constant"
    assert drill["pattern_params"]["rate"] == 260
    assert len(drill["failures"]) == 2
    assert drill["failures"][0]["at_s"] == 30
    assert drill["failures"][0]["kind"] == "down"
    assert drill["failures"][1]["at_s"] == 70
    assert drill["failures"][1]["kind"] == "restore"

    # Re-running startup must not duplicate the seeded scenarios.
    with TestClient(app) as client:
        resp2 = client.get("/scenarios")
        assert resp2.status_code == 200
        assert len(resp2.json()) == 3


def test_scenario_crud_lifecycle() -> None:
    client, _session_cls, test_engine, tmpdir = _isolated_client()
    try:
        # Initial list contains the 3 seeds.
        list_resp = client.get("/scenarios")
        assert list_resp.status_code == 200
        assert len(list_resp.json()) == 3

        # Create
        create_resp = client.post("/scenarios", json=_valid_scenario_payload())
        assert create_resp.status_code == 201
        created = create_resp.json()
        scenario_id = created["id"]
        assert created["name"] == "Custom API Test"
        assert created["config"]["algorithm"] == "round_robin"
        assert len(created["config"]["servers"]) == 2

        # Read
        get_resp = client.get(f"/scenarios/{scenario_id}")
        assert get_resp.status_code == 200
        assert get_resp.json()["id"] == scenario_id

        # Update
        updated_payload = _valid_scenario_payload(
            name="Updated API Test",
            algorithm="weighted_round_robin",
            duration_s=45,
        )
        put_resp = client.put(f"/scenarios/{scenario_id}", json=updated_payload)
        assert put_resp.status_code == 200
        updated = put_resp.json()
        assert updated["name"] == "Updated API Test"
        assert updated["config"]["algorithm"] == "weighted_round_robin"
        assert updated["config"]["duration_s"] == 45

        # Delete
        del_resp = client.delete(f"/scenarios/{scenario_id}")
        assert del_resp.status_code == 200
        assert del_resp.json() == {"status": "deleted", "id": scenario_id}

        # Confirm 404 after delete on GET/PUT/DELETE
        missing_get = client.get(f"/scenarios/{scenario_id}")
        assert missing_get.status_code == 404
        assert "not found" in missing_get.json()["detail"].lower()

        assert client.put(f"/scenarios/{scenario_id}", json=updated_payload).status_code == 404
        assert client.delete(f"/scenarios/{scenario_id}").status_code == 404
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()
        tmpdir.cleanup()


@pytest.mark.parametrize(
    ("overrides", "expected_fragment"),
    [
        (
            {
                "servers": [
                    {"id": "dup", "name": "A", "capacity_rps": 100.0},
                    {"id": "dup", "name": "B", "capacity_rps": 100.0},
                ]
            },
            "server ids must be unique",
        ),
        ({"algorithm": "ip_hash"}, "Invalid algorithm"),
        ({"pattern": "burst"}, "Invalid pattern"),
        ({"servers": []}, "at least one server"),
        ({"duration_s": 0}, "duration_s must be positive"),
        (
            {"failures": [{"at_s": 5, "server_id": "s1", "kind": "crash"}]},
            "Invalid failure kind",
        ),
    ],
)
def test_invalid_scenario_returns_422_with_clear_message(
    overrides: dict[str, Any],
    expected_fragment: str,
) -> None:
    client, _session_cls, test_engine, tmpdir = _isolated_client()
    try:
        bad_payload = _valid_scenario_payload(**overrides)
        resp = client.post("/scenarios", json=bad_payload)
        assert resp.status_code == 422
        assert expected_fragment in resp.text

        # PUT also validates with Scenario.from_dict and rejects invalid configs.
        put_resp = client.put("/scenarios/1", json=bad_payload)
        assert put_resp.status_code == 422
        assert expected_fragment in put_resp.text
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()
        tmpdir.cleanup()


def test_runs_endpoints_create_list_get_metrics_and_events() -> None:
    client, session_cls, test_engine, tmpdir = _isolated_client()
    try:
        # 1. POST /runs with scenario_id
        run_from_id_resp = client.post("/runs", json={"scenario_id": 1})
        assert run_from_id_resp.status_code == 201
        run1 = run_from_id_resp.json()
        assert run1["scenario_id"] == 1
        assert run1["status"] == "created"
        assert run1["algorithm"] == "least_connections"
        assert run1["summary"] is None

        # 2. POST /runs with inline scenario config
        inline_cfg = _valid_scenario_payload(algorithm="random")
        run_inline_resp = client.post("/runs", json={"config": inline_cfg})
        assert run_inline_resp.status_code == 201
        run2 = run_inline_resp.json()
        assert run2["scenario_id"] is None
        assert run2["status"] == "created"
        assert run2["algorithm"] == "random"

        # Also accepts 'scenario' key for inline config
        run_inline_alias = client.post("/runs", json={"scenario": inline_cfg})
        assert run_inline_alias.status_code == 201
        assert run_inline_alias.json()["status"] == "created"

        # 3. Invalid POST /runs cases -> 404 or 422
        missing_sc = client.post("/runs", json={"scenario_id": 9999})
        assert missing_sc.status_code == 404
        assert "not found" in missing_sc.json()["detail"].lower()

        empty_body = client.post("/runs", json={})
        assert empty_body.status_code == 422

        both_body = client.post(
            "/runs",
            json={"scenario_id": 1, "config": inline_cfg},
        )
        assert both_body.status_code == 422

        bad_algo_override = client.post(
            "/runs",
            json={"scenario_id": 1, "algorithm": "magic_hash"},
        )
        assert bad_algo_override.status_code == 422
        assert "Invalid algorithm" in bad_algo_override.text

        bad_inline = client.post(
            "/runs",
            json={
                "config": _valid_scenario_payload(
                    servers=[
                        {"id": "s1", "name": "S1", "capacity_rps": 50},
                        {"id": "s1", "name": "S2", "capacity_rps": 50},
                    ]
                )
            },
        )
        assert bad_inline.status_code == 422
        assert "server ids must be unique" in bad_inline.text

        # 4. GET /runs and GET /runs/{id}
        list_resp = client.get("/runs")
        assert list_resp.status_code == 200
        assert len(list_resp.json()) == 3

        get_resp = client.get(f"/runs/{run1['id']}")
        assert get_resp.status_code == 200
        assert get_resp.json()["id"] == run1["id"]

        assert client.get("/runs/99999").status_code == 404

        # 5. Seed metric and event rows for run1, then query /metrics and /events
        with session_cls() as session:
            session.add_all(
                [
                    MetricModel(
                        run_id=run1["id"],
                        t=0,
                        offered_rps=250.0,
                        served_rps=250.0,
                        error_rate=0.0,
                        p50_ms=16.0,
                        p95_ms=28.0,
                        p99_ms=35.0,
                    ),
                    MetricModel(
                        run_id=run1["id"],
                        t=1,
                        offered_rps=270.0,
                        served_rps=270.0,
                        error_rate=0.0,
                        p50_ms=18.0,
                        p95_ms=32.0,
                        p99_ms=41.0,
                    ),
                    EventModel(run_id=run1["id"], t=0, message="Simulation started"),
                    EventModel(run_id=run1["id"], t=1, message="Step checkpoint"),
                ]
            )
            session.commit()

        metrics_resp = client.get(f"/runs/{run1['id']}/metrics")
        assert metrics_resp.status_code == 200
        metrics_data = metrics_resp.json()
        assert [m["t"] for m in metrics_data] == [0, 1]
        assert metrics_data[0]["offered_rps"] == 250.0

        events_resp = client.get(f"/runs/{run1['id']}/events")
        assert events_resp.status_code == 200
        events_data = events_resp.json()
        assert [e["message"] for e in events_data] == [
            "Simulation started",
            "Step checkpoint",
        ]

        assert client.get("/runs/99999/metrics").status_code == 404
        assert client.get("/runs/99999/events").status_code == 404
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()
        tmpdir.cleanup()
