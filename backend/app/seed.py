from __future__ import annotations

import json

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import ScenarioModel
from loadlens.cli import default_servers
from loadlens.models import AutoscalePolicy, FailureEvent, Scenario
from loadlens.traffic import default_params


def build_default_scenarios() -> list[Scenario]:
    """Construct the three default Load Lens scenarios using engine models."""
    return [
        Scenario(
            name="Default mixed wave",
            servers=default_servers(),
            pattern="wave",
            pattern_params=default_params("wave"),
            algorithm="least_connections",
            duration_s=90,
            seed=42,
        ),
        Scenario(
            name="Black Friday spike",
            servers=default_servers(),
            pattern="spike",
            pattern_params=default_params("spike"),
            algorithm="least_connections",
            duration_s=90,
            seed=42,
            autoscale=AutoscalePolicy(enabled=True),
        ),
        Scenario(
            name="Server failure drill",
            servers=default_servers(),
            pattern="constant",
            pattern_params={"rate": 260},
            algorithm="weighted_round_robin",
            duration_s=100,
            seed=42,
            failures=[
                FailureEvent(at_s=30, server_id="srv-01", kind="down"),
                FailureEvent(at_s=70, server_id="srv-01", kind="restore"),
            ],
        ),
    ]


def seed_default_scenarios(db: Session) -> int:
    """Seed the scenarios table on startup if it is currently empty."""
    existing_count = db.scalar(select(func.count()).select_from(ScenarioModel))
    if existing_count and existing_count > 0:
        return 0

    defaults = build_default_scenarios()
    for scenario in defaults:
        db.add(
            ScenarioModel(
                name=scenario.name,
                config_json=json.dumps(scenario.to_dict()),
            )
        )
    db.commit()
    return len(defaults)
