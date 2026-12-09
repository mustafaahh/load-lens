from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import inspect
from sqlalchemy.orm import Session

import loadlens
from app.config import get_settings
from app.db import build_engine, create_tables
from app.main import app
from app.models import (
    EventModel,
    MetricModel,
    RunModel,
    ScenarioModel,
    ServerStatModel,
)


def test_health_endpoint_and_startup_tables() -> None:
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

        cors_response = client.get(
            "/health",
            headers={"Origin": "http://localhost:5173"},
        )
        assert cors_response.status_code == 200
        assert cors_response.headers.get("access-control-allow-origin") == (
            "http://localhost:5173"
        )

        docs_response = client.get("/docs")
        assert docs_response.status_code == 200
        assert "swagger-ui" in docs_response.text.lower()

    settings = get_settings()
    assert settings.db_path.exists()

    check_engine = build_engine(settings.database_url)
    try:
        inspector = inspect(check_engine)
        expected_tables = {
            "scenarios": {"id", "name", "config_json", "created_at"},
            "runs": {
                "id",
                "scenario_id",
                "algorithm",
                "status",
                "config_json",
                "started_at",
                "ended_at",
                "summary_json",
            },
            "metrics": {
                "id",
                "run_id",
                "t",
                "offered_rps",
                "served_rps",
                "error_rate",
                "p50_ms",
                "p95_ms",
                "p99_ms",
            },
            "server_stats": {
                "id",
                "run_id",
                "t",
                "server_id",
                "utilization",
                "traffic_share",
                "active_connections",
                "healthy",
            },
            "events": {"id", "run_id", "t", "message"},
        }
        actual_tables = set(inspector.get_table_names())
        assert expected_tables.keys() <= actual_tables
        for table_name, expected_cols in expected_tables.items():
            actual_cols = {col["name"] for col in inspector.get_columns(table_name)}
            assert actual_cols == expected_cols
    finally:
        check_engine.dispose()


def test_orm_models_and_engine_package_import() -> None:
    assert hasattr(loadlens, "__path__")

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "test_schema.db"
        test_engine = build_engine(f"sqlite:///{db_file.as_posix()}")
        try:
            create_tables(test_engine)
            with Session(test_engine) as session:
                scenario = ScenarioModel(name="Demo", config_json="{}")
                session.add(scenario)
                session.flush()

                run = RunModel(
                    scenario_id=None,
                    algorithm="round_robin",
                    status="completed",
                    config_json="{}",
                    started_at=datetime.now(timezone.utc),
                    ended_at=datetime.now(timezone.utc),
                    summary_json="{}",
                )
                session.add(run)
                session.flush()

                session.add(
                    MetricModel(
                        run_id=run.id,
                        t=0,
                        offered_rps=100.0,
                        served_rps=100.0,
                        error_rate=0.0,
                        p50_ms=15.0,
                        p95_ms=25.0,
                        p99_ms=30.0,
                    )
                )
                session.add(
                    ServerStatModel(
                        run_id=run.id,
                        t=0,
                        server_id="srv-01",
                        utilization=0.5,
                        traffic_share=1.0,
                        active_connections=2,
                        healthy=True,
                    )
                )
                session.add(EventModel(run_id=run.id, t=0, message="Run started"))
                session.commit()

                assert session.get(ScenarioModel, scenario.id) is not None
                assert session.get(RunModel, run.id) is not None
        finally:
            test_engine.dispose()
