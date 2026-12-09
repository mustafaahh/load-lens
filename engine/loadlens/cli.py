from __future__ import annotations

import argparse
from collections.abc import Sequence

from loadlens.metrics import RunSummary, summarize
from loadlens.models import (
    VALID_ALGORITHMS,
    VALID_PATTERNS,
    AutoscalePolicy,
    Scenario,
    ServerConfig,
    StepResult,
)
from loadlens.simulator import Simulation
from loadlens.traffic import default_params

_DEFAULT_SERVERS: tuple[tuple[str, float, int], ...] = (
    ("srv-01", 120.0, 3),
    ("srv-02", 120.0, 3),
    ("srv-03", 80.0, 2),
    ("srv-04", 80.0, 2),
    ("srv-05", 40.0, 1),
)


def default_servers() -> list[ServerConfig]:
    """Return the default 5-server pool for CLI simulations."""
    return [
        ServerConfig(id=srv_id, name=srv_id, capacity_rps=cap, weight=weight)
        for srv_id, cap, weight in _DEFAULT_SERVERS
    ]


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser for the Load Lens CLI."""
    parser = argparse.ArgumentParser(
        prog="loadlens.cli",
        description="Run a Load Lens simulation scenario and print a summary.",
    )
    parser.add_argument(
        "--algorithm",
        choices=VALID_ALGORITHMS,
        default="round_robin",
        help="Load balancing algorithm id.",
    )
    parser.add_argument(
        "--pattern",
        choices=VALID_PATTERNS,
        default="constant",
        help="Traffic arrival pattern.",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=60,
        help="Simulation duration in seconds.",
    )
    parser.add_argument(
        "--seed",
        type=int,
        default=42,
        help="Deterministic PRNG seed.",
    )
    parser.add_argument(
        "--autoscale",
        action="store_true",
        help="Enable auto-scaling policy.",
    )
    return parser


def format_report(
    scenario: Scenario,
    summary: RunSummary,
    results: Sequence[StepResult],
) -> str:
    """Format simulation results and RunSummary into a readable text table."""
    lines: list[str] = [
        f"Load Lens Simulation: {scenario.name}",
        (
            f"Algorithm: {scenario.algorithm} | Pattern: {scenario.pattern} | "
            f"Duration: {scenario.duration_s}s | Seed: {scenario.seed} | "
            f"Autoscale: {'on' if scenario.autoscale.enabled else 'off'}"
        ),
        "",
        "Summary Metrics",
        "-" * 50,
        f"{'Total Requests':<24} {summary.total_requests}",
        f"{'Total Errors':<24} {summary.total_errors}",
        f"{'Error Rate':<24} {summary.error_rate * 100:.2f}%",
        f"{'Avg Served RPS':<24} {summary.avg_served_rps:.2f}",
        f"{'p50 / p95 / p99 (ms)':<24} {summary.p50_ms:.2f} / {summary.p95_ms:.2f} / {summary.p99_ms:.2f}",
        f"{'Peak p95 (ms)':<24} {summary.peak_p95_ms:.2f}",
        f"{'Avg Fairness':<24} {summary.avg_fairness:.4f}",
        f"{'SLA Violations (s)':<24} {summary.sla_violation_seconds}",
        "",
        "Per-Server Breakdown",
        f"{'Server':<10} {'Traffic Share':>14} {'Avg Util':>12} {'Requests Handled':>18}",
        "-" * 58,
    ]

    for srv in summary.per_server:
        lines.append(
            f"{srv.id:<10} {srv.traffic_share * 100:>13.2f}% "
            f"{srv.avg_utilization * 100:>11.2f}% {srv.requests_handled:>18}"
        )

    events = [
        (step.t, event)
        for step in results
        for event in step.events
    ]
    lines.append("")
    lines.append("Events")
    lines.append("-" * 50)
    if events:
        for t, event in events:
            lines.append(f"  t={t:>3}s  {event}")
    else:
        lines.append("  (none)")

    return "\n".join(lines)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint."""
    args = build_parser().parse_args(argv)
    scenario = Scenario(
        name="CLI Default Scenario",
        servers=default_servers(),
        pattern=args.pattern,
        pattern_params=default_params(args.pattern),
        algorithm=args.algorithm,
        duration_s=args.duration,
        seed=args.seed,
        autoscale=AutoscalePolicy(enabled=args.autoscale),
    )
    results = Simulation(scenario).run()
    summary = summarize(results)
    print(format_report(scenario, summary, results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
