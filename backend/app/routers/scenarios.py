from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import ScenarioModel
from app.schemas import (
    DeleteResponse,
    ScenarioConfigSchema,
    ScenarioResponse,
)

router = APIRouter(prefix="/scenarios", tags=["scenarios"])


def _get_scenario_or_404(db: Session, scenario_id: int) -> ScenarioModel:
    scenario = db.get(ScenarioModel, scenario_id)
    if scenario is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Scenario {scenario_id} not found.",
        )
    return scenario


def _to_scenario_response(row: ScenarioModel) -> ScenarioResponse:
    parsed = json.loads(row.config_json)
    return ScenarioResponse(
        id=row.id,
        name=row.name,
        config=ScenarioConfigSchema.model_validate(parsed),
        created_at=row.created_at,
    )


@router.get("", response_model=list[ScenarioResponse])
def list_scenarios(db: Session = Depends(get_db)) -> list[ScenarioResponse]:
    """List all saved scenarios ordered by id."""
    rows = db.scalars(select(ScenarioModel).order_by(ScenarioModel.id.asc())).all()
    return [_to_scenario_response(row) for row in rows]


@router.post(
    "",
    response_model=ScenarioResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_scenario(
    payload: ScenarioConfigSchema,
    db: Session = Depends(get_db),
) -> ScenarioResponse:
    """Validate via engine Scenario.from_dict and persist a new scenario."""
    engine_scenario = payload.to_engine()
    row = ScenarioModel(
        name=engine_scenario.name,
        config_json=json.dumps(engine_scenario.to_dict()),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return _to_scenario_response(row)


@router.get("/{scenario_id}", response_model=ScenarioResponse)
def get_scenario(
    scenario_id: int,
    db: Session = Depends(get_db),
) -> ScenarioResponse:
    """Fetch a single scenario by id."""
    row = _get_scenario_or_404(db, scenario_id)
    return _to_scenario_response(row)


@router.put("/{scenario_id}", response_model=ScenarioResponse)
def update_scenario(
    scenario_id: int,
    payload: ScenarioConfigSchema,
    db: Session = Depends(get_db),
) -> ScenarioResponse:
    """Validate and update an existing scenario."""
    row = _get_scenario_or_404(db, scenario_id)
    engine_scenario = payload.to_engine()
    row.name = engine_scenario.name
    row.config_json = json.dumps(engine_scenario.to_dict())
    db.commit()
    db.refresh(row)
    return _to_scenario_response(row)


@router.delete("/{scenario_id}", response_model=DeleteResponse)
def delete_scenario(
    scenario_id: int,
    db: Session = Depends(get_db),
) -> DeleteResponse:
    """Delete an existing scenario by id."""
    row = _get_scenario_or_404(db, scenario_id)
    db.delete(row)
    db.commit()
    return DeleteResponse(id=scenario_id)
