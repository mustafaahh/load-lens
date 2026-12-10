from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from loadlens.analysis import VALID_GOALS
from loadlens.models import Scenario


class HealthResponse(BaseModel):
    """Health check payload."""

    status: str = "ok"


class ServerConfigSchema(BaseModel):
    """Backend server configuration matching loadlens.models.ServerConfig."""

    id: str
    name: str
    capacity_rps: float
    weight: int = 1
    base_latency_ms: float = 15.0
    max_queue_seconds: float = 2.0


class AutoscalePolicySchema(BaseModel):
    """Autoscaling configuration matching loadlens.models.AutoscalePolicy."""

    enabled: bool = False
    scale_up_util: float = 0.75
    scale_down_util: float = 0.30
    cooldown_s: int = 10
    min_servers: int = 2
    max_servers: int = 8
    template: ServerConfigSchema | None = None


class FailureEventSchema(BaseModel):
    """Scheduled failure event matching loadlens.models.FailureEvent."""

    at_s: int
    server_id: str
    kind: str
    factor: float = 0.5


class ScenarioConfigSchema(BaseModel):
    """Complete scenario payload validated via the engine's Scenario.from_dict."""

    name: str
    servers: list[ServerConfigSchema]
    pattern: str
    pattern_params: dict[str, Any] = Field(default_factory=dict)
    algorithm: str
    duration_s: int
    seed: int
    health_interval_s: int = 2
    health_threshold: int = 3
    sticky_sessions: bool = False
    autoscale: AutoscalePolicySchema = Field(default_factory=AutoscalePolicySchema)
    failures: list[FailureEventSchema] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_with_engine(self) -> ScenarioConfigSchema:
        Scenario.from_dict(self.model_dump())
        return self

    def to_engine(self) -> Scenario:
        """Convert this validated schema into an engine Scenario dataclass."""
        return Scenario.from_dict(self.model_dump())


class ScenarioResponse(BaseModel):
    """Saved scenario response returned by /scenarios endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    config: ScenarioConfigSchema
    created_at: datetime


class DeleteResponse(BaseModel):
    """Deletion confirmation response."""

    status: str = "deleted"
    id: int


class RunCreateRequest(BaseModel):
    """Request body for POST /runs: either scenario_id or inline scenario/config."""

    scenario_id: int | None = None
    scenario: ScenarioConfigSchema | None = None
    config: ScenarioConfigSchema | None = None
    algorithm: str | None = None

    @model_validator(mode="after")
    def _check_source(self) -> RunCreateRequest:
        has_inline = self.scenario is not None or self.config is not None
        if self.scenario is not None and self.config is not None:
            raise ValueError("Provide either 'scenario' or 'config', not both.")
        if self.scenario_id is not None and has_inline:
            raise ValueError(
                "Provide either 'scenario_id' or an inline scenario config, not both."
            )
        if self.scenario_id is None and not has_inline:
            raise ValueError(
                "Provide either 'scenario_id' or an inline scenario config."
            )
        return self


class RunResponse(BaseModel):
    """Run metadata and summary returned by /runs endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    scenario_id: int | None = None
    algorithm: str
    status: str
    config: ScenarioConfigSchema
    started_at: datetime | None = None
    ended_at: datetime | None = None
    summary: dict[str, Any] | None = None


class MetricSchema(BaseModel):
    """Per-second metric row returned by GET /runs/{id}/metrics."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: int
    t: int
    offered_rps: float
    served_rps: float
    error_rate: float
    p50_ms: float
    p95_ms: float
    p99_ms: float


class ServerStatSchema(BaseModel):
    """Per-second server stat row."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: int
    t: int
    server_id: str
    utilization: float
    traffic_share: float
    active_connections: int
    healthy: bool


class EventSchema(BaseModel):
    """Run event row returned by GET /runs/{id}/events."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    run_id: int
    t: int
    message: str


MAX_SWEEP_LEVELS = 25


class CompareRequest(BaseModel):
    """Request body for POST /analysis/compare."""

    scenario: ScenarioConfigSchema
    sla_p95_ms: float = 300.0

    @model_validator(mode="before")
    @classmethod
    def _accept_flat_scenario(cls, data: Any) -> Any:
        if isinstance(data, Mapping) and "scenario" not in data and "servers" in data:
            copied = dict(data)
            sla = copied.pop("sla_p95_ms", 300.0)
            return {"scenario": copied, "sla_p95_ms": sla}
        return data

    @model_validator(mode="after")
    def _validate_sla(self) -> CompareRequest:
        if self.sla_p95_ms <= 0:
            raise ValueError("sla_p95_ms must be positive.")
        return self


class CompareAlgorithmResult(BaseModel):
    """Per-algorithm summary and SLA pass/fail flag."""

    summary: dict[str, Any]
    sla_passed: bool


class CompareResponse(BaseModel):
    """Response body for POST /analysis/compare."""

    sla_p95_ms: float
    results: dict[str, CompareAlgorithmResult]


class SweepRequest(BaseModel):
    """Request body for POST /analysis/sweep."""

    scenario: ScenarioConfigSchema
    min_load: float
    max_load: float
    step: float
    seconds_per_level: int = 30
    p95_limit_ms: float = 500.0
    error_limit: float = 0.01

    @model_validator(mode="after")
    def _validate_range(self) -> SweepRequest:
        if self.min_load < 0:
            raise ValueError("min_load must be non-negative.")
        if self.max_load < self.min_load:
            raise ValueError("max_load must be greater than or equal to min_load.")
        if self.step <= 0:
            raise ValueError("step must be positive.")
        if self.seconds_per_level <= 0:
            raise ValueError("seconds_per_level must be positive.")
        if len(self.build_load_levels()) > MAX_SWEEP_LEVELS:
            raise ValueError(
                f"Sweep requests are limited to at most {MAX_SWEEP_LEVELS} load levels; "
                "reduce load range or increase step."
            )
        return self

    def build_load_levels(self) -> list[float]:
        """Generate ordered load levels from min_load to max_load by step."""
        levels: list[float] = []
        index = 0
        while True:
            level = round(self.min_load + index * self.step, 6)
            if level > self.max_load + 1e-9:
                break
            levels.append(level)
            index += 1
            if len(levels) > MAX_SWEEP_LEVELS:
                break
        return levels


class SweepPointSchema(BaseModel):
    """Single point in an algorithm load sweep."""

    load_rps: float
    p95_ms: float
    true_p95_ms: float
    error_rate: float


class SweepAlgorithmResult(BaseModel):
    """Sweep points and breaking point for one algorithm."""

    points: list[SweepPointSchema]
    breaking_point_rps: float | None = None


class SweepResponse(BaseModel):
    """Response body for POST /analysis/sweep."""

    load_levels: list[float]
    results: dict[str, SweepAlgorithmResult]


class RecommendRequest(BaseModel):
    """Request body for POST /analysis/recommend."""

    scenario: ScenarioConfigSchema
    goal: str

    @model_validator(mode="after")
    def _validate_goal(self) -> RecommendRequest:
        if self.goal not in VALID_GOALS:
            valid = ", ".join(VALID_GOALS)
            raise ValueError(f"Invalid goal {self.goal!r}. Must be one of: {valid}.")
        return self


class RankedAlgorithmSchema(BaseModel):
    """Single ranked algorithm item in a recommendation."""

    algorithm: str
    rank: int
    p95_ms: float
    error_rate: float
    avg_fairness: float
    summary: dict[str, Any]


class RecommendResponse(BaseModel):
    """Response body for POST /analysis/recommend."""

    goal: str
    best_algorithm: str
    ranking: list[RankedAlgorithmSchema]
    reason: str


class CapacityRequest(BaseModel):
    """Request body for POST /analysis/capacity."""

    target_rps: float
    template: ServerConfigSchema | None = None
    target_utilization: float = 0.7

    @model_validator(mode="after")
    def _validate_capacity(self) -> CapacityRequest:
        if self.target_rps < 0:
            raise ValueError("target_rps must be non-negative.")
        if self.template is not None and self.template.capacity_rps <= 0:
            raise ValueError("template.capacity_rps must be positive.")
        if not (0.0 < self.target_utilization <= 1.0):
            raise ValueError("target_utilization must be in (0, 1].")
        return self


class CapacityResponse(BaseModel):
    """Response body for POST /analysis/capacity."""

    servers_needed: int
    target_rps: float
    server_capacity_rps: float
    target_utilization: float
    total_capacity_rps: float
    explanation: str


class ReportCreateRequest(BaseModel):
    """Request body for POST /reports: run_id or scenario config plus sla_p95_ms."""

    run_id: int | None = None
    scenario: ScenarioConfigSchema | None = None
    config: ScenarioConfigSchema | None = None
    sla_p95_ms: float = 300.0

    @model_validator(mode="before")
    @classmethod
    def _accept_flat_scenario(cls, data: Any) -> Any:
        if (
            isinstance(data, Mapping)
            and "scenario" not in data
            and "config" not in data
            and "run_id" not in data
            and "servers" in data
        ):
            copied = dict(data)
            sla = copied.pop("sla_p95_ms", 300.0)
            return {"scenario": copied, "sla_p95_ms": sla}
        return data

    @model_validator(mode="after")
    def _validate_request(self) -> ReportCreateRequest:
        has_inline = self.scenario is not None or self.config is not None
        if self.scenario is not None and self.config is not None:
            raise ValueError("Provide either 'scenario' or 'config', not both.")
        if self.run_id is not None and has_inline:
            raise ValueError(
                "Provide either 'run_id' or an inline scenario config, not both."
            )
        if self.run_id is None and not has_inline:
            raise ValueError(
                "Provide either 'run_id' or an inline scenario config."
            )
        if not math.isfinite(self.sla_p95_ms) or self.sla_p95_ms <= 0:
            raise ValueError("sla_p95_ms must be a finite positive number.")
        return self


class ReportCreateResponse(BaseModel):
    """Response body for POST /reports."""

    report_id: str
    download_url: str
