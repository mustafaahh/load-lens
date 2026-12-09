from __future__ import annotations

import json

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_db
from app.models import RunModel
from app.runtime import RunManager
from loadlens.models import Scenario

router = APIRouter(tags=["live"])


def _session_factory_from_db(db: Session) -> sessionmaker[Session]:
    return sessionmaker(
        bind=db.get_bind(),
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@router.websocket("/ws/runs/{run_id}")
async def stream_run(
    websocket: WebSocket,
    run_id: int,
    db: Session = Depends(get_db),
) -> None:
    """Stream live 1-second simulation ticks and accept control messages over WebSocket."""
    await websocket.accept()

    run_row = db.get(RunModel, run_id)
    if run_row is None:
        await websocket.send_json(
            {"type": "error", "message": f"Run {run_id} not found."}
        )
        await websocket.close(code=1008)
        return

    if run_row.status == "finished":
        await websocket.send_json(
            {"type": "error", "message": f"Run {run_id} has already finished."}
        )
        await websocket.close(code=1008)
        return

    scenario = Scenario.from_dict(json.loads(run_row.config_json))
    session_factory = _session_factory_from_db(db)
    db.close()

    run_manager: RunManager = websocket.app.state.run_manager
    run_manager.start_run(run_id, scenario, session_factory, websocket=websocket)

    try:
        while True:
            try:
                raw_text = await websocket.receive_text()
            except WebSocketDisconnect:
                break

            try:
                payload = json.loads(raw_text)
            except json.JSONDecodeError:
                await websocket.send_json(
                    {"type": "error", "message": "Invalid JSON control message."}
                )
                continue

            error_payload, should_close = await run_manager.handle_control(
                run_id,
                payload,
            )
            if error_payload is not None:
                await websocket.send_json(error_payload)
            if should_close:
                await websocket.close(code=1000)
                break
    finally:
        run_manager.detach(run_id, websocket)
