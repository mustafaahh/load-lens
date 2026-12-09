from __future__ import annotations

import asyncio
import copy
import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import WebSocket
from sqlalchemy import delete
from sqlalchemy.orm import Session, sessionmaker

from app.models import EventModel, MetricModel, RunModel, ServerStatModel
from loadlens.metrics import summarize
from loadlens.models import VALID_PATTERNS, Scenario, ServerConfig, StepResult
from loadlens.simulator import Simulation

VALID_SPEEDS: tuple[int, ...] = (1, 2, 4)
BATCH_SIZE = 5


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _initial_server_num(servers: list[ServerConfig]) -> int:
    highest = len(servers)
    for srv in servers:
        suffix = ""
        for ch in reversed(srv.id):
            if ch.isdigit():
                suffix = ch + suffix
            else:
                break
        if suffix:
            highest = max(highest, int(suffix))
    return highest + 1


def _build_tick_payload(
    step: StepResult,
    algorithm: str,
    state: str,
) -> dict[str, Any]:
    return {
        "type": "tick",
        "t": step.t,
        "offered_rps": step.offered_rps,
        "served_rps": step.served_rps,
        "error_rate": step.error_rate,
        "p50_ms": step.p50_ms,
        "p95_ms": step.p95_ms,
        "p99_ms": step.p99_ms,
        "algorithm": algorithm,
        "servers": [srv.to_dict() for srv in step.servers],
        "events": list(step.events),
        "sample_requests": list(step.sample_requests),
        "state": state,
    }


@dataclass
class RunSession:
    """In-memory execution state and batch buffers for an active simulation run."""

    run_id: int
    initial_scenario: Scenario
    scenario: Scenario
    sim: Simulation
    session_factory: sessionmaker[Session]
    algorithm: str
    speed: int = 1
    state: str = "running"
    stop_requested: bool = False
    finalized: bool = False
    steps: list[StepResult] = field(default_factory=list)
    known_server_ids: set[str] = field(default_factory=set)
    next_server_num: int = 1
    pending_metrics: list[MetricModel] = field(default_factory=list)
    pending_server_stats: list[ServerStatModel] = field(default_factory=list)
    pending_events: list[EventModel] = field(default_factory=list)
    subscribers: set[WebSocket] = field(default_factory=set)
    wake_event: asyncio.Event = field(default_factory=asyncio.Event)
    speed_changed: bool = False
    task: asyncio.Task[None] | None = None


class RunManager:
    """Manages active Simulation instances keyed by run_id and their asyncio tick loops."""

    def __init__(self) -> None:
        self.runs: dict[int, Simulation] = {}
        self._sessions: dict[int, RunSession] = {}

    def get_session(self, run_id: int) -> RunSession | None:
        """Return the active RunSession for run_id, if present."""
        return self._sessions.get(run_id)

    def start_run(
        self,
        run_id: int,
        scenario: Scenario,
        session_factory: sessionmaker[Session],
        websocket: WebSocket | None = None,
    ) -> RunSession:
        """Create and start an asyncio tick loop for run_id, or return the existing one."""
        existing = self._sessions.get(run_id)
        if existing is not None:
            if websocket is not None:
                existing.subscribers.add(websocket)
            return existing

        initial = copy.deepcopy(scenario)
        working = copy.deepcopy(scenario)
        sim = Simulation(working)
        session = RunSession(
            run_id=run_id,
            initial_scenario=initial,
            scenario=working,
            sim=sim,
            session_factory=session_factory,
            algorithm=working.algorithm,
            known_server_ids={srv.id for srv in working.servers},
            next_server_num=_initial_server_num(working.servers),
        )
        if websocket is not None:
            session.subscribers.add(websocket)
        self._set_run_status(session, "running", started_at=_utcnow())
        self.runs[run_id] = sim
        self._sessions[run_id] = session
        session.task = asyncio.create_task(self._run_loop(session))
        return session

    def attach(self, run_id: int, websocket: WebSocket) -> None:
        """Subscribe a WebSocket client to tick broadcasts for run_id."""
        session = self._sessions.get(run_id)
        if session is not None:
            session.subscribers.add(websocket)

    def detach(self, run_id: int, websocket: WebSocket) -> None:
        """Unsubscribe a WebSocket client from tick broadcasts for run_id."""
        session = self._sessions.get(run_id)
        if session is not None:
            session.subscribers.discard(websocket)

    async def stop_run(self, run_id: int) -> None:
        """Stop an active run, flush batches, summarize metrics, and mark finished."""
        session = self._sessions.get(run_id)
        if session is None:
            return
        session.stop_requested = True
        session.wake_event.set()
        if session.task is not None and not session.task.done():
            await session.task
        else:
            self._finalize_run(session)
            self._cleanup_session(run_id)

    async def shutdown(self) -> None:
        """Stop all active runs cleanly on application shutdown."""
        for run_id in list(self._sessions.keys()):
            await self.stop_run(run_id)

    async def handle_control(
        self,
        run_id: int,
        message: Any,
    ) -> tuple[dict[str, Any] | None, bool]:
        """Process a client WebSocket control message.

        Returns (error_payload_or_none, should_close_connection).
        """
        session = self._sessions.get(run_id)
        if session is None:
            return {"type": "error", "message": f"Run {run_id} is not active."}, True

        if not isinstance(message, Mapping):
            return {
                "type": "error",
                "message": "Control message must be a JSON object.",
            }, False

        action = message.get("action")
        if not isinstance(action, str) or not action:
            return {
                "type": "error",
                "message": "Control message must include a string 'action'.",
            }, False

        if action == "stop":
            await self.stop_run(run_id)
            return None, True

        try:
            self._apply_action(session, action, message)
        except (ValueError, TypeError) as exc:
            return {"type": "error", "message": str(exc)}, False

        return None, False

    def _apply_action(
        self,
        session: RunSession,
        action: str,
        message: Mapping[str, Any],
    ) -> None:
        if action == "pause":
            session.state = "paused"
            self._set_run_status(session, "paused")
            session.wake_event.set()
            return
        if action == "resume":
            session.state = "running"
            self._set_run_status(session, "running")
            session.wake_event.set()
            return
        if action == "set_speed":
            value = message.get("value")
            if isinstance(value, bool) or not isinstance(value, int) or value not in VALID_SPEEDS:
                raise ValueError("Speed value must be 1, 2, or 4.")
            session.speed = value
            session.speed_changed = True
            session.wake_event.set()
            return
        if action == "set_algorithm":
            algo = message.get("value")
            if not isinstance(algo, str):
                raise ValueError("Algorithm 'value' must be a string.")
            session.sim.set_algorithm(algo)
            session.algorithm = algo
            return
        if action == "inject_failure":
            server_id = self._require_server_id(message)
            kind = message.get("kind", "down")
            if not isinstance(kind, str):
                raise ValueError("Failure 'kind' must be a string.")
            factor = float(message.get("factor", 0.5))
            session.sim.inject_failure(server_id, kind, factor=factor)
            return
        if action == "restore":
            server_id = self._require_server_id(message)
            session.sim.inject_failure(server_id, "restore")
            return
        if action == "add_server":
            config = self._parse_new_server(session, message)
            session.sim.add_server(config)
            session.known_server_ids.add(config.id)
            return
        if action == "set_pattern":
            pattern = message.get("pattern")
            params = message.get("params", {})
            if not isinstance(pattern, str) or pattern not in VALID_PATTERNS:
                valid = ", ".join(VALID_PATTERNS)
                raise ValueError(f"Invalid pattern {pattern!r}. Must be one of: {valid}.")
            if not isinstance(params, Mapping):
                raise ValueError("Pattern 'params' must be a JSON object.")
            if pattern == "wave" and float(params.get("period_s", 36)) <= 0:
                raise ValueError("Wave 'period_s' must be positive.")
            session.sim.set_pattern(pattern, params)
            return
        if action == "reset":
            self._reset_session(session)
            return
        raise ValueError(f"Unknown action {action!r}.")

    @staticmethod
    def _require_server_id(message: Mapping[str, Any]) -> str:
        server_id = message.get("server_id")
        if not isinstance(server_id, str) or not server_id:
            raise ValueError("Control message must include a non-empty 'server_id'.")
        return server_id

    @staticmethod
    def _parse_new_server(
        session: RunSession,
        message: Mapping[str, Any],
    ) -> ServerConfig:
        raw_cap = message.get("capacity_rps")
        if raw_cap is None or isinstance(raw_cap, bool):
            raise ValueError("'capacity_rps' must be a positive number.")
        capacity_rps = float(raw_cap)
        if capacity_rps <= 0:
            raise ValueError("'capacity_rps' must be positive.")

        raw_weight = message.get("weight", 1)
        if isinstance(raw_weight, bool) or not isinstance(raw_weight, int) or raw_weight < 1:
            raise ValueError("'weight' must be a positive integer.")

        raw_id = message.get("id")
        if raw_id is not None:
            if not isinstance(raw_id, str) or not raw_id:
                raise ValueError("'id' must be a non-empty string.")
            server_id = raw_id
        else:
            server_id = f"srv-{session.next_server_num:02d}"
            while server_id in session.known_server_ids:
                session.next_server_num += 1
                server_id = f"srv-{session.next_server_num:02d}"
            session.next_server_num += 1

        name = str(message.get("name", server_id))
        return ServerConfig(
            id=server_id,
            name=name,
            capacity_rps=capacity_rps,
            weight=raw_weight,
        )

    def _reset_session(self, session: RunSession) -> None:
        session.scenario = copy.deepcopy(session.initial_scenario)
        session.sim = Simulation(session.scenario)
        self.runs[session.run_id] = session.sim
        session.algorithm = session.scenario.algorithm
        session.steps.clear()
        session.pending_metrics.clear()
        session.pending_server_stats.clear()
        session.pending_events.clear()
        session.known_server_ids = {srv.id for srv in session.scenario.servers}
        session.next_server_num = _initial_server_num(session.scenario.servers)

        with session.session_factory() as db:
            db.execute(delete(MetricModel).where(MetricModel.run_id == session.run_id))
            db.execute(delete(ServerStatModel).where(ServerStatModel.run_id == session.run_id))
            db.execute(delete(EventModel).where(EventModel.run_id == session.run_id))
            run_row = db.get(RunModel, session.run_id)
            if run_row is not None:
                run_row.algorithm = session.algorithm
                run_row.status = session.state
                run_row.started_at = _utcnow()
                run_row.ended_at = None
                run_row.summary_json = None
            db.commit()

        session.wake_event.set()

    async def _run_loop(self, session: RunSession) -> None:
        loop = asyncio.get_running_loop()
        try:
            while not session.stop_requested:
                if session.state == "paused":
                    session.wake_event.clear()
                    if session.state == "paused" and not session.stop_requested:
                        await session.wake_event.wait()
                    continue

                if session.sim.t >= session.scenario.duration_s:
                    break

                step = session.sim.step()
                tick_time = loop.time()
                session.steps.append(step)
                session.known_server_ids.update(srv.server_id for srv in step.servers)
                self._buffer_step(session, step)

                reached_end = session.sim.t >= session.scenario.duration_s
                if reached_end:
                    self._finalize_run(session)
                    tick_state = "finished"
                else:
                    tick_state = session.state

                payload = _build_tick_payload(step, session.algorithm, tick_state)
                await self._broadcast(session, payload)

                if reached_end:
                    await self._close_subscribers(session)
                    break

                await self._wait_next_tick(session, tick_time)
        finally:
            self._finalize_run(session)
            self._cleanup_session(session.run_id)

    async def _wait_next_tick(self, session: RunSession, tick_time: float) -> None:
        while not session.stop_requested and session.state != "paused":
            deadline = tick_time + (1.0 / session.speed)
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return
            session.wake_event.clear()
            session.speed_changed = False
            try:
                await asyncio.wait_for(session.wake_event.wait(), timeout=remaining)
            except TimeoutError:
                return
            if not session.speed_changed:
                return

    async def _broadcast(
        self,
        session: RunSession,
        payload: dict[str, Any],
    ) -> None:
        dead: list[WebSocket] = []
        for ws in list(session.subscribers):
            try:
                await ws.send_json(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            session.subscribers.discard(ws)

    async def _close_subscribers(self, session: RunSession) -> None:
        for ws in list(session.subscribers):
            try:
                await ws.close(code=1000)
            except Exception:
                pass
            session.subscribers.discard(ws)

    def _buffer_step(self, session: RunSession, step: StepResult) -> None:
        session.pending_metrics.append(
            MetricModel(
                run_id=session.run_id,
                t=step.t,
                offered_rps=step.offered_rps,
                served_rps=step.served_rps,
                error_rate=step.error_rate,
                p50_ms=step.p50_ms,
                p95_ms=step.p95_ms,
                p99_ms=step.p99_ms,
            )
        )
        for srv in step.servers:
            session.pending_server_stats.append(
                ServerStatModel(
                    run_id=session.run_id,
                    t=step.t,
                    server_id=srv.server_id,
                    utilization=srv.utilization,
                    traffic_share=srv.traffic_share,
                    active_connections=srv.active_connections,
                    healthy=srv.healthy,
                )
            )
        for msg in step.events:
            session.pending_events.append(
                EventModel(
                    run_id=session.run_id,
                    t=step.t,
                    message=msg,
                )
            )
        if len(session.pending_metrics) >= BATCH_SIZE:
            self._flush_batches(session)

    def _flush_batches(self, session: RunSession) -> None:
        if (
            not session.pending_metrics
            and not session.pending_server_stats
            and not session.pending_events
        ):
            return
        with session.session_factory() as db:
            if session.pending_metrics:
                db.add_all(session.pending_metrics)
            if session.pending_server_stats:
                db.add_all(session.pending_server_stats)
            if session.pending_events:
                db.add_all(session.pending_events)
            db.commit()
        session.pending_metrics.clear()
        session.pending_server_stats.clear()
        session.pending_events.clear()

    def _set_run_status(
        self,
        session: RunSession,
        status_value: str,
        started_at: datetime | None = None,
    ) -> None:
        with session.session_factory() as db:
            run_row = db.get(RunModel, session.run_id)
            if run_row is not None:
                run_row.status = status_value
                if started_at is not None and run_row.started_at is None:
                    run_row.started_at = started_at
                db.commit()

    def _finalize_run(self, session: RunSession) -> None:
        if session.finalized:
            return
        session.finalized = True
        session.state = "finished"
        self._flush_batches(session)
        summary = summarize(session.steps)
        with session.session_factory() as db:
            run_row = db.get(RunModel, session.run_id)
            if run_row is not None:
                run_row.status = "finished"
                run_row.algorithm = session.algorithm
                run_row.ended_at = _utcnow()
                run_row.summary_json = json.dumps(summary.to_dict())
                db.commit()

    def _cleanup_session(self, run_id: int) -> None:
        self.runs.pop(run_id, None)
        self._sessions.pop(run_id, None)
