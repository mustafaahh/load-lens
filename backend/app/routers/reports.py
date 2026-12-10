from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import RunModel
from app.reports import generate_report, resolve_report_path
from app.schemas import ReportCreateRequest, ReportCreateResponse
from loadlens.models import Scenario

router = APIRouter(prefix="/reports", tags=["reports"])


def _resolve_report_scenario(
    payload: ReportCreateRequest,
    db: Session,
) -> tuple[Scenario, int | None]:
    if payload.run_id is not None:
        run_row = db.get(RunModel, payload.run_id)
        if run_row is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Run {payload.run_id} not found.",
            )
        try:
            config_dict = json.loads(run_row.config_json)
            scenario = Scenario.from_dict(config_dict)
        except (json.JSONDecodeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid scenario configuration on run {payload.run_id}: {exc}",
            ) from exc
        return scenario, run_row.id

    inline = payload.scenario or payload.config
    assert inline is not None
    return inline.to_engine(), None


@router.post("", response_model=ReportCreateResponse)
async def create_report(
    payload: ReportCreateRequest,
    db: Session = Depends(get_db),
) -> ReportCreateResponse:
    """Generate a PDF analysis report for a scenario config or run_id."""
    scenario, run_id = _resolve_report_scenario(payload, db)
    generated = await asyncio.to_thread(
        generate_report,
        scenario,
        payload.sla_p95_ms,
        run_id=run_id,
    )
    return ReportCreateResponse(
        report_id=generated.report_id,
        download_url=generated.download_url,
    )


@router.get("/{report_id}/download")
def download_report(report_id: str) -> FileResponse:
    """Download a previously generated PDF report by report_id."""
    pdf_path = resolve_report_path(report_id)
    if pdf_path is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Report {report_id!r} not found.",
        )
    return FileResponse(
        path=pdf_path,
        media_type="application/pdf",
        filename=f"{report_id}.pdf",
    )
