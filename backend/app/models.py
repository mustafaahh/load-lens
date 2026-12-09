from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ScenarioModel(Base):
    """Saved load balancing scenario configuration."""

    __tablename__ = "scenarios"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    config_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=_utcnow,
        nullable=False,
    )

    runs: Mapped[list[RunModel]] = relationship(back_populates="scenario")


class RunModel(Base):
    """Simulation or live run record and serialized summary."""

    __tablename__ = "runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scenario_id: Mapped[int | None] = mapped_column(
        ForeignKey("scenarios.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    algorithm: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    config_json: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    summary_json: Mapped[str | None] = mapped_column(Text, nullable=True)

    scenario: Mapped[ScenarioModel | None] = relationship(back_populates="runs")
    metrics: Mapped[list[MetricModel]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )
    server_stats: Mapped[list[ServerStatModel]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )
    events: Mapped[list[EventModel]] = relationship(
        back_populates="run",
        cascade="all, delete-orphan",
    )


class MetricModel(Base):
    """Per-second aggregated latency and throughput metrics for a run."""

    __tablename__ = "metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    t: Mapped[int] = mapped_column(Integer, nullable=False)
    offered_rps: Mapped[float] = mapped_column(Float, nullable=False)
    served_rps: Mapped[float] = mapped_column(Float, nullable=False)
    error_rate: Mapped[float] = mapped_column(Float, nullable=False)
    p50_ms: Mapped[float] = mapped_column(Float, nullable=False)
    p95_ms: Mapped[float] = mapped_column(Float, nullable=False)
    p99_ms: Mapped[float] = mapped_column(Float, nullable=False)

    run: Mapped[RunModel] = relationship(back_populates="metrics")


class ServerStatModel(Base):
    """Per-second per-server telemetry snapshot for a run."""

    __tablename__ = "server_stats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    t: Mapped[int] = mapped_column(Integer, nullable=False)
    server_id: Mapped[str] = mapped_column(String(128), nullable=False)
    utilization: Mapped[float] = mapped_column(Float, nullable=False)
    traffic_share: Mapped[float] = mapped_column(Float, nullable=False)
    active_connections: Mapped[int] = mapped_column(Integer, nullable=False)
    healthy: Mapped[bool] = mapped_column(Boolean, nullable=False)

    run: Mapped[RunModel] = relationship(back_populates="server_stats")


class EventModel(Base):
    """Lifecycle, failure, recovery, or autoscaling event recorded during a run."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    t: Mapped[int] = mapped_column(Integer, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)

    run: Mapped[RunModel] = relationship(back_populates="events")
