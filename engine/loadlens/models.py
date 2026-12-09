from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping

VALID_ALGORITHMS: tuple[str, ...] = (
    "round_robin",
    "weighted_round_robin",
    "least_connections",
    "random",
)
VALID_PATTERNS: tuple[str, ...] = ("constant", "ramp", "spike", "wave")
VALID_FAILURE_KINDS: tuple[str, ...] = ("down", "restore", "slow")


@dataclass
class ServerConfig:
    """Configuration for a backend server instance."""

    id: str
    name: str
    capacity_rps: float
    weight: int = 1
    base_latency_ms: float = 15.0
    max_queue_seconds: float = 2.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this server configuration to a JSON-compatible dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ServerConfig:
        """Deserialize a ServerConfig from a mapping."""
        return cls(
            id=str(data["id"]),
            name=str(data["name"]),
            capacity_rps=float(data["capacity_rps"]),
            weight=int(data.get("weight", 1)),
            base_latency_ms=float(data.get("base_latency_ms", 15.0)),
            max_queue_seconds=float(data.get("max_queue_seconds", 2.0)),
        )


def _default_autoscale_template() -> ServerConfig:
    """Create the default server template used when autoscaling adds servers."""
    return ServerConfig(
        id="autoscale-template",
        name="Autoscale Server",
        capacity_rps=80.0,
        weight=2,
    )


@dataclass
class AutoscalePolicy:
    """Autoscaling thresholds, limits, and server template configuration."""

    enabled: bool = False
    scale_up_util: float = 0.75
    scale_down_util: float = 0.30
    cooldown_s: int = 10
    min_servers: int = 2
    max_servers: int = 8
    template: ServerConfig = field(default_factory=_default_autoscale_template)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this autoscale policy to a JSON-compatible dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AutoscalePolicy:
        """Deserialize an AutoscalePolicy from a mapping."""
        raw_template = data.get("template")
        template = (
            ServerConfig.from_dict(raw_template)
            if raw_template is not None
            else _default_autoscale_template()
        )
        return cls(
            enabled=bool(data.get("enabled", False)),
            scale_up_util=float(data.get("scale_up_util", 0.75)),
            scale_down_util=float(data.get("scale_down_util", 0.30)),
            cooldown_s=int(data.get("cooldown_s", 10)),
            min_servers=int(data.get("min_servers", 2)),
            max_servers=int(data.get("max_servers", 8)),
            template=template,
        )


@dataclass
class FailureEvent:
    """Scheduled server failure, slowdown, or recovery event."""

    at_s: int
    server_id: str
    kind: str
    factor: float = 0.5

    def __post_init__(self) -> None:
        if self.kind not in VALID_FAILURE_KINDS:
            raise ValueError(
                f"Invalid failure kind {self.kind!r}. "
                f"Must be one of: {', '.join(VALID_FAILURE_KINDS)}."
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this failure event to a JSON-compatible dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> FailureEvent:
        """Deserialize a FailureEvent from a mapping."""
        return cls(
            at_s=int(data["at_s"]),
            server_id=str(data["server_id"]),
            kind=str(data["kind"]),
            factor=float(data.get("factor", 0.5)),
        )


@dataclass
class Scenario:
    """Complete simulation scenario definition."""

    name: str
    servers: list[ServerConfig]
    pattern: str
    pattern_params: dict[str, Any]
    algorithm: str
    duration_s: int
    seed: int
    health_interval_s: int = 2
    health_threshold: int = 3
    sticky_sessions: bool = False
    autoscale: AutoscalePolicy = field(default_factory=AutoscalePolicy)
    failures: list[FailureEvent] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.algorithm not in VALID_ALGORITHMS:
            raise ValueError(
                f"Invalid algorithm {self.algorithm!r}. "
                f"Must be one of: {', '.join(VALID_ALGORITHMS)}."
            )
        if self.pattern not in VALID_PATTERNS:
            raise ValueError(
                f"Invalid pattern {self.pattern!r}. "
                f"Must be one of: {', '.join(VALID_PATTERNS)}."
            )
        if not self.servers:
            raise ValueError("Scenario must include at least one server.")
        seen_ids: set[str] = set()
        for server in self.servers:
            if server.id in seen_ids:
                raise ValueError(
                    f"Duplicate server id {server.id!r}; server ids must be unique."
                )
            seen_ids.add(server.id)
        if self.duration_s <= 0:
            raise ValueError(
                f"duration_s must be positive, got {self.duration_s}."
            )

    def to_dict(self) -> dict[str, Any]:
        """Serialize this scenario to a JSON-compatible dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Scenario:
        """Deserialize a Scenario from a mapping."""
        raw_autoscale = data.get("autoscale")
        autoscale = (
            AutoscalePolicy.from_dict(raw_autoscale)
            if raw_autoscale is not None
            else AutoscalePolicy()
        )
        return cls(
            name=str(data["name"]),
            servers=[ServerConfig.from_dict(s) for s in data["servers"]],
            pattern=str(data["pattern"]),
            pattern_params=copy.deepcopy(dict(data.get("pattern_params", {}))),
            algorithm=str(data["algorithm"]),
            duration_s=int(data["duration_s"]),
            seed=int(data["seed"]),
            health_interval_s=int(data.get("health_interval_s", 2)),
            health_threshold=int(data.get("health_threshold", 3)),
            sticky_sessions=bool(data.get("sticky_sessions", False)),
            autoscale=autoscale,
            failures=[
                FailureEvent.from_dict(f) for f in data.get("failures", [])
            ],
        )


@dataclass
class ServerStat:
    """Per-server metrics snapshot for a single simulation step."""

    server_id: str
    name: str
    healthy: bool
    actually_up: bool
    utilization: float
    traffic_share: float
    active_connections: int
    queue_length: int
    requests_handled: int

    def to_dict(self) -> dict[str, Any]:
        """Serialize this server snapshot to a JSON-compatible dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ServerStat:
        """Deserialize a ServerStat from a mapping."""
        return cls(
            server_id=str(data["server_id"]),
            name=str(data["name"]),
            healthy=bool(data["healthy"]),
            actually_up=bool(data["actually_up"]),
            utilization=float(data["utilization"]),
            traffic_share=float(data["traffic_share"]),
            active_connections=int(data["active_connections"]),
            queue_length=int(data["queue_length"]),
            requests_handled=int(data["requests_handled"]),
        )


@dataclass
class StepResult:
    """Aggregated simulation metrics and samples for one second step."""

    t: int
    offered_rps: float
    served_rps: float
    dropped: int
    error_rate: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    servers: list[ServerStat] = field(default_factory=list)
    events: list[str] = field(default_factory=list)
    sample_requests: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialize this step result to a JSON-compatible dict."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> StepResult:
        """Deserialize a StepResult from a mapping."""
        return cls(
            t=int(data["t"]),
            offered_rps=float(data["offered_rps"]),
            served_rps=float(data["served_rps"]),
            dropped=int(data["dropped"]),
            error_rate=float(data["error_rate"]),
            p50_ms=float(data["p50_ms"]),
            p95_ms=float(data["p95_ms"]),
            p99_ms=float(data["p99_ms"]),
            servers=[ServerStat.from_dict(s) for s in data.get("servers", [])],
            events=[str(e) for e in data.get("events", [])],
            sample_requests=[
                copy.deepcopy(dict(req))
                for req in data.get("sample_requests", [])
            ],
        )
