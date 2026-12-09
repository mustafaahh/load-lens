from __future__ import annotations

import copy
import math
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

from loadlens.metrics import RunSummary, summarize
from loadlens.models import VALID_ALGORITHMS, Scenario, ServerConfig
from loadlens.simulator import Simulation

_DISPLAY_P95_CAP_MS = 1500.0
VALID_GOALS: tuple[str, ...] = ("lowest_latency", "fewest_errors", "fairest")

_ALGORITHM_LABELS: dict[str, str] = {
    "round_robin": "Round Robin",
    "weighted_round_robin": "Weighted Round Robin",
    "least_connections": "Least Connections",
    "random": "Random",
}


@dataclass
class SweepPoint:
    """Single offered-load measurement point in an algorithm load sweep."""

    load_rps: float
    p95_ms: float
    true_p95_ms: float
    error_rate: float

    def to_dict(self) -> dict[str, Any]:
        """Serialize this sweep point to a JSON-compatible dict."""
        return asdict(self)


@dataclass
class RankedAlgorithm:
    """Ranked algorithm performance entry produced by recommend()."""

    algorithm: str
    rank: int
    p95_ms: float
    error_rate: float
    avg_fairness: float
    summary: RunSummary

    def to_dict(self) -> dict[str, Any]:
        """Serialize this ranked algorithm entry to a JSON-compatible dict."""
        return asdict(self)


@dataclass
class Recommendation:
    """Algorithm recommendation with full ranking and metric-backed reason."""

    goal: str
    best_algorithm: str
    ranking: list[RankedAlgorithm]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this recommendation to a JSON-compatible dict."""
        return asdict(self)


@dataclass
class CapacityPlan:
    """Server capacity sizing calculation for a target request rate."""

    servers_needed: int
    target_rps: float
    server_capacity_rps: float
    target_utilization: float
    total_capacity_rps: float
    explanation: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize this capacity plan to a JSON-compatible dict."""
        return asdict(self)


def compare(scenario: Scenario) -> dict[str, RunSummary]:
    """Run the same scenario with the same seed once for each of the 4 algorithms."""
    summaries: dict[str, RunSummary] = {}
    for algorithm_id in VALID_ALGORITHMS:
        variant = replace(copy.deepcopy(scenario), algorithm=algorithm_id)
        results = Simulation(variant).run()
        summaries[algorithm_id] = summarize(results)
    return summaries


def sweep(
    scenario: Scenario,
    load_levels: Sequence[float],
    seconds_per_level: int = 30,
) -> dict[str, list[SweepPoint]]:
    """Sweep constant offered load levels across all 4 algorithms using scenario servers."""
    if seconds_per_level <= 0:
        raise ValueError(
            f"seconds_per_level must be positive, got {seconds_per_level}."
        )
    levels = [float(level) for level in load_levels]
    for level in levels:
        if level < 0:
            raise ValueError(f"load_levels must be non-negative, got {level}.")

    sweep_results: dict[str, list[SweepPoint]] = {}
    for algorithm_id in VALID_ALGORITHMS:
        points: list[SweepPoint] = []
        for load_rps in levels:
            level_scenario = Scenario(
                name=f"{scenario.name} (sweep {load_rps:g} RPS)",
                servers=copy.deepcopy(scenario.servers),
                pattern="constant",
                pattern_params={"rate": load_rps},
                algorithm=algorithm_id,
                duration_s=seconds_per_level,
                seed=scenario.seed,
                health_interval_s=scenario.health_interval_s,
                health_threshold=scenario.health_threshold,
                sticky_sessions=scenario.sticky_sessions,
            )
            summary = summarize(Simulation(level_scenario).run())
            points.append(
                SweepPoint(
                    load_rps=load_rps,
                    p95_ms=min(summary.p95_ms, _DISPLAY_P95_CAP_MS),
                    true_p95_ms=summary.p95_ms,
                    error_rate=summary.error_rate,
                )
            )
        sweep_results[algorithm_id] = points
    return sweep_results


def _read_point(point: SweepPoint | Mapping[str, Any]) -> tuple[float, float, float]:
    if isinstance(point, Mapping):
        load_rps = float(point["load_rps"])
        p95_ms = float(point.get("true_p95_ms", point["p95_ms"]))
        error_rate = float(point["error_rate"])
        return load_rps, p95_ms, error_rate
    return float(point.load_rps), float(point.true_p95_ms), float(point.error_rate)


def breaking_point(
    points: Sequence[SweepPoint | Mapping[str, Any]],
    p95_limit_ms: float = 500.0,
    error_limit: float = 0.01,
) -> float | None:
    """Return the first load level where p95 or error rate exceeds its limit, or None."""
    ordered = sorted(points, key=lambda pt: _read_point(pt)[0])
    for point in ordered:
        load_rps, p95_ms, error_rate = _read_point(point)
        if p95_ms > p95_limit_ms or error_rate > error_limit:
            return load_rps
    return None


def _goal_primary_value(goal: str, summary: RunSummary) -> float:
    if goal == "lowest_latency":
        return summary.p95_ms
    if goal == "fewest_errors":
        return summary.error_rate
    return summary.avg_fairness


def _goal_sort_key(goal: str, summary: RunSummary) -> tuple[float, float, float]:
    if goal == "lowest_latency":
        return (summary.p95_ms, summary.error_rate, -summary.avg_fairness)
    if goal == "fewest_errors":
        return (summary.error_rate, summary.p95_ms, -summary.avg_fairness)
    return (-summary.avg_fairness, summary.error_rate, summary.p95_ms)


def _pick_comparison_entry(
    goal: str,
    ranking: list[RankedAlgorithm],
) -> RankedAlgorithm:
    best = ranking[0]
    best_metric = _goal_primary_value(goal, best.summary)
    if best.algorithm != "round_robin":
        for entry in ranking[1:]:
            if (
                entry.algorithm == "round_robin"
                and _goal_primary_value(goal, entry.summary) != best_metric
            ):
                return entry
    for entry in ranking[1:]:
        if _goal_primary_value(goal, entry.summary) != best_metric:
            return entry
    return ranking[1]


def _format_reason(
    goal: str,
    best: RankedAlgorithm,
    other: RankedAlgorithm,
) -> str:
    best_label = _ALGORITHM_LABELS.get(best.algorithm, best.algorithm)
    other_label = _ALGORITHM_LABELS.get(other.algorithm, other.algorithm)
    if goal == "lowest_latency":
        return (
            f"{best_label} gives a p95 of {best.p95_ms:.1f} ms versus "
            f"{other.p95_ms:.1f} ms for {other_label} at this load"
        )
    if goal == "fewest_errors":
        return (
            f"{best_label} has an error rate of {best.error_rate * 100:.2f}% "
            f"({best.summary.total_errors} errors) versus "
            f"{other.error_rate * 100:.2f}% ({other.summary.total_errors} errors) "
            f"for {other_label} at this load"
        )
    return (
        f"{best_label} achieves a fairness index of {best.avg_fairness:.3f} versus "
        f"{other.avg_fairness:.3f} for {other_label} at this load"
    )


def recommend(scenario: Scenario, goal: str) -> Recommendation:
    """Compare all algorithms on scenario and recommend the best one for goal."""
    if goal not in VALID_GOALS:
        valid = ", ".join(VALID_GOALS)
        raise ValueError(f"Invalid goal {goal!r}. Must be one of: {valid}.")

    summaries = compare(scenario)
    ordered_ids = sorted(
        VALID_ALGORITHMS,
        key=lambda algo_id: _goal_sort_key(goal, summaries[algo_id]),
    )
    ranking = [
        RankedAlgorithm(
            algorithm=algo_id,
            rank=index + 1,
            p95_ms=summaries[algo_id].p95_ms,
            error_rate=summaries[algo_id].error_rate,
            avg_fairness=summaries[algo_id].avg_fairness,
            summary=summaries[algo_id],
        )
        for index, algo_id in enumerate(ordered_ids)
    ]
    comparison = _pick_comparison_entry(goal, ranking)
    return Recommendation(
        goal=goal,
        best_algorithm=ranking[0].algorithm,
        ranking=ranking,
        reason=_format_reason(goal, ranking[0], comparison),
    )


def capacity_plan(
    target_rps: float,
    template: ServerConfig,
    target_utilization: float = 0.7,
) -> CapacityPlan:
    """Compute how many template servers are needed for target_rps at target_utilization."""
    if target_rps < 0:
        raise ValueError(f"target_rps must be non-negative, got {target_rps}.")
    if template.capacity_rps <= 0:
        raise ValueError(
            f"template.capacity_rps must be positive, got {template.capacity_rps}."
        )
    if not (0.0 < target_utilization <= 1.0):
        raise ValueError(
            f"target_utilization must be in (0, 1], got {target_utilization}."
        )

    effective_rps = template.capacity_rps * target_utilization
    if target_rps == 0:
        servers_needed = 0
    else:
        servers_needed = max(1, math.ceil((target_rps / effective_rps) - 1e-12))

    total_capacity = servers_needed * template.capacity_rps
    util_pct = round(target_utilization * 100.0, 2)
    noun = "server" if servers_needed == 1 else "servers"
    explanation = (
        f"You need {servers_needed} {noun} at {template.capacity_rps:g} RPS capacity "
        f"to serve {target_rps:g} RPS at {util_pct:g}% target utilization "
        f"({total_capacity:g} total RPS capacity)."
    )
    return CapacityPlan(
        servers_needed=servers_needed,
        target_rps=float(target_rps),
        server_capacity_rps=float(template.capacity_rps),
        target_utilization=float(target_utilization),
        total_capacity_rps=float(total_capacity),
        explanation=explanation,
    )
