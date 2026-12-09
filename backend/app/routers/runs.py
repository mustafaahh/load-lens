from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import EventModel, MetricModel, RunModel, ScenarioModel
from app.schemas import (
    EventSchema,
    MetricSchema,
    RunCreateRequest,
    RunResponse,
    ScenarioConfigSchema,
)
from loadlens.models import Scenario

router = APIRouter(prefix="/runs", tags=["runs"])


def _get_run_or_404(db: Session, run_id: int) -> RunModel:
    run = db.get(RunModel, run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Run {run_id} not found.",
        )
    return run


def _to_run_response(row: RunModel) -> RunResponse:
    parsed_config = json.loads(row.config_json)
    parsed_summary: dict[str, Any] | None = (
        json.loads(row.summary_json) if row.summary_json is not None else None
    )
    return RunResponse(
        id=row.id,
        scenario_id=row.scenario_id,
        algorithm=row.algorithm,
        status=row.status,
        config=ScenarioConfigSchema.model_validate(parsed_config),
        started_at=row.started_at,
        ended_at=row.ended_at,
        summary=parsed_summary,
    )


def _resolve_run_scenario(
    payload: RunCreateRequest,
    db: Session,
) -> tuple[int | None, Scenario]:
    if payload.scenario_id is not None:
        scenario_row = db.get(ScenarioModel, payload.scenario_id)
        if scenario_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Scenario {payload.scenario_id} not found.",
            )
        config_dict: dict[str, Any] = json.loads(scenario_row.config_json)
        scenario_id: int | None = scenario_row.id
    else:
        inline = payload.scenario or payload.config
        assert inline is not None
        config_dict = inline.model_dump()
        scenario_id = None

    if payload.algorithm is not None:
        config_dict["algorithm"] = payload.algorithm

    try:
        engine_scenario = Scenario.from_dict(config_dict)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return scenario_id, engine_scenario


@router.post(
    "",
    response_model=RunResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_run(
    payload: RunCreateRequest,
    db: Session = Depends(get_db),
) -> RunResponse:
    """Create a new simulation run with status 'created' without starting it."""
    scenario_id, engine_scenario = _resolve_run_scenario(payload, db)
    row = RunModel(
        scenario_id=scenario_id,
        algorithm=engine_scenario.algorithm,
        status="created",
        config_json=json.dumps(engine_scenario.to_dict()),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_run_response(row)


@router.get("", response_model=list[RunResponse])
def list_runs(db: Session = Depends(get_db)) -> list[RunResponse]:
    """List all simulation runs ordered newest first."""
    rows = db.scalars(select(RunModel).order_by(RunModel.id.desc())).all()
    return [_to_run_response(row) for row in rows]


@router.get("/{run_id}", response_model=RunResponse)
def get_run(
    run_id: int,
    db: Session = Depends(get_db),
) -> RunResponse:
    """Fetch a single run by id."""
    row = _get_run_or_404(db, run_id)
    return _to_run_response(row)


@router.get("/{run_id}/metrics", response_model=list[MetricSchema])
def get_run_metrics(
    run_id: int,
    db: Session = Depends(get_db),
) -> list[MetricModel]:
    """Fetch per-second metrics rows for a run."""
    _get_run_or_404(db, run_id)
    return list(
        db.scalars(
            select(MetricModel)
            .where(MetricModel.run_id == run_id)
            .order_by(MetricModel.t.asc(), MetricModel.id.asc())
        ).all()
    )


@router.get("/{run_id}/events", response_model=list[EventSchema])
def get_run_events(
    run_id: int,
    db: Session = Depends(get_db),
) -> list[EventModel]:
    """Fetch recorded event rows for a run."""
    _get_run_or_404(db, run_id)
    return list(
        db.scalars(
            select(EventModel)
            .where(EventModel.run_id == run_id)
            .order_by(EventModel.t.asc(), EventModel.id.asc())
        ).all()
    )
