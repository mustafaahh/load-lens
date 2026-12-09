from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from loadlens.models import StepResult


def percentile(values: Sequence[float], p: float) -> float:
    """Compute the nearest-rank percentile of values; returns 0.0 when empty."""
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = math.ceil((p / 100.0) * len(ordered))
    index = max(0, min(len(ordered) - 1, rank - 1))
    return float(ordered[index])


def jain_fairness(values: Sequence[float]) -> float:
    """Compute Jain's fairness index; returns 1.0 for empty or all-zero lists."""
    n = len(values)
    if n == 0:
        return 1.0
    total = sum(values)
    sum_sq = sum(x * x for x in values)
    if sum_sq == 0:
        return 1.0
    return float((total * total) / (n * sum_sq))


@dataclass
class ServerSummary:
    """Aggregated per-server summary across a simulation run."""

    id: str
    traffic_share: float
    avg_utilization: float
    requests_handled: int

    def to_dict(self) -> dict[str, Any]:
        """Serialize this server summary to a JSON-compatible dict."""
        return asdict(self)


@dataclass
class RunSummary:
    """Aggregated summary metrics for a complete simulation run."""

    total_requests: int
    total_errors: int
    error_rate: float
    avg_served_rps: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    peak_p95_ms: float
    avg_fairness: float
    per_server: list[ServerSummary] = field(default_factory=list)
    failure_detection_seconds: list[int] = field(default_factory=list)
    sla_violation_seconds: int = 0

    def to_dict(self) -> dict[str, Any]:
        """Serialize this run summary to a JSON-compatible dict."""
        return asdict(self)


def _weighted_latencies(results: Sequence[StepResult]) -> tuple[float, float, float]:
    total_served = sum(step.served_rps for step in results)
    if total_served <= 0:
        return 0.0, 0.0, 0.0
    p50 = sum(step.p50_ms * step.served_rps for step in results) / total_served
    p95 = sum(step.p95_ms * step.served_rps for step in results) / total_served
    p99 = sum(step.p99_ms * step.served_rps for step in results) / total_served
    return p50, p95, p99


def _compute_per_server(
    results: Sequence[StepResult],
    total_requests: int,
) -> list[ServerSummary]:
    acc: dict[str, dict[str, float | int]] = {}
    for step in results:
        for srv in step.servers:
            entry = acc.setdefault(
                srv.server_id,
                {"routed": 0.0, "util_sum": 0.0, "steps": 0, "handled": 0},
            )
            entry["routed"] = float(entry["routed"]) + (srv.traffic_share * step.offered_rps)
            entry["util_sum"] = float(entry["util_sum"]) + srv.utilization
            entry["steps"] = int(entry["steps"]) + 1
            entry["handled"] = int(entry["handled"]) + srv.requests_handled

    summaries: list[ServerSummary] = []
    for server_id, entry in acc.items():
        steps = int(entry["steps"])
        traffic_share = (
            float(entry["routed"]) / total_requests if total_requests > 0 else 0.0
        )
        avg_util = float(entry["util_sum"]) / steps if steps > 0 else 0.0
        summaries.append(
            ServerSummary(
                id=server_id,
                traffic_share=traffic_share,
                avg_utilization=avg_util,
                requests_handled=int(entry["handled"]),
            )
        )
    return summaries


def _compute_failure_detections(results: Sequence[StepResult]) -> list[int]:
    prev_up: dict[str, bool] = {}
    prev_healthy: dict[str, bool] = {}
    down_started_at: dict[str, int] = {}
    detections: list[int] = []

    for step in results:
        for srv in step.servers:
            was_up = prev_up.get(srv.server_id, True)
            was_healthy = prev_healthy.get(srv.server_id, True)

            if was_up and not srv.actually_up:
                down_started_at[srv.server_id] = step.t
            elif not was_up and srv.actually_up and srv.healthy:
                down_started_at.pop(srv.server_id, None)

            if was_healthy and not srv.healthy and srv.server_id in down_started_at:
                detections.append(step.t - down_started_at.pop(srv.server_id))

            prev_up[srv.server_id] = srv.actually_up
            prev_healthy[srv.server_id] = srv.healthy

    return detections


def summarize(
    results: Sequence[StepResult],
    sla_p95_ms: float = 300.0,
) -> RunSummary:
    """Compute run-level summary metrics from per-second StepResult items."""
    if not results:
        return RunSummary(
            total_requests=0,
            total_errors=0,
            error_rate=0.0,
            avg_served_rps=0.0,
            p50_ms=0.0,
            p95_ms=0.0,
            p99_ms=0.0,
            peak_p95_ms=0.0,
            avg_fairness=1.0,
            per_server=[],
            failure_detection_seconds=[],
            sla_violation_seconds=0,
        )

    total_requests = int(round(sum(step.offered_rps for step in results)))
    total_errors = sum(step.dropped for step in results)
    if total_requests > 0:
        error_rate = min(1.0, total_errors / total_requests)
    else:
        error_rate = 1.0 if total_errors > 0 else 0.0

    avg_served_rps = sum(step.served_rps for step in results) / len(results)
    p50_ms, p95_ms, p99_ms = _weighted_latencies(results)
    peak_p95_ms = max(step.p95_ms for step in results)

    fairness_per_step = [
        jain_fairness([srv.utilization for srv in step.servers if srv.healthy])
        for step in results
    ]
    avg_fairness = sum(fairness_per_step) / len(fairness_per_step)

    sla_violation_seconds = sum(
        1 for step in results if step.p95_ms > sla_p95_ms
    )

    return RunSummary(
        total_requests=total_requests,
        total_errors=total_errors,
        error_rate=error_rate,
        avg_served_rps=avg_served_rps,
        p50_ms=p50_ms,
        p95_ms=p95_ms,
        p99_ms=p99_ms,
        peak_p95_ms=peak_p95_ms,
        avg_fairness=avg_fairness,
        per_server=_compute_per_server(results, total_requests),
        failure_detection_seconds=_compute_failure_detections(results),
        sla_violation_seconds=sla_violation_seconds,
    )
