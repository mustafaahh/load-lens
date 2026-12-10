from __future__ import annotations

import io
import math
import re
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

import matplotlib

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.platypus import (
    Flowable,
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from app.config import get_settings
from loadlens import analysis as engine_analysis
from loadlens.metrics import RunSummary
from loadlens.models import VALID_ALGORITHMS, AutoscalePolicy, Scenario
from loadlens.traffic import default_params

DEFAULT_SLA_P95_MS = 300.0
DEFAULT_SWEEP_SECONDS_PER_LEVEL = 30
_SAFE_REPORT_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")

ALGORITHM_LABELS: dict[str, str] = {
    "round_robin": "Round Robin",
    "weighted_round_robin": "Weighted Round Robin",
    "least_connections": "Least Connections",
    "random": "Random",
}

_SWEEP_SHORT_LABELS: dict[str, str] = {
    "round_robin": "Round\nRobin",
    "weighted_round_robin": "Weighted\nRound Robin",
    "least_connections": "Least\nConnections",
    "random": "Random",
}

_DARK_BLUE_HEX = "#0F2C59"
_MEDIUM_BLUE_HEX = "#1E4E8C"
_LIGHT_BLUE_HEX = "#EAF1F8"
_BORDER_BLUE_HEX = "#C5D5E8"
_PASS_GREEN_HEX = "#166534"
_FAIL_RED_HEX = "#B91C1C"

DARK_BLUE = colors.HexColor(_DARK_BLUE_HEX)
MEDIUM_BLUE = colors.HexColor(_MEDIUM_BLUE_HEX)
LIGHT_BLUE = colors.HexColor(_LIGHT_BLUE_HEX)
BORDER_BLUE = colors.HexColor(_BORDER_BLUE_HEX)
WHITE = colors.white
TEXT_DARK = colors.HexColor("#1F2937")
TEXT_MUTED = colors.HexColor("#4B5563")
PASS_GREEN = colors.HexColor(_PASS_GREEN_HEX)
PASS_BG = colors.HexColor("#DCFCE7")
FAIL_RED = colors.HexColor(_FAIL_RED_HEX)
FAIL_BG = colors.HexColor("#FEE2E2")

_ALGO_LINE_STYLES: dict[str, tuple[str, str]] = {
    "round_robin": (_DARK_BLUE_HEX, "o"),
    "weighted_round_robin": ("#0D9488", "s"),
    "least_connections": ("#D97706", "^"),
    "random": ("#DC2626", "D"),
}


@dataclass(frozen=True)
class ReportData:
    """All computed simulation and analysis data rendered into a Load Lens PDF."""

    report_id: str
    scenario: Scenario
    sla_p95_ms: float
    generated_at: datetime
    run_id: int | None
    comparison: dict[str, RunSummary]
    sweep_levels: list[float]
    sweep_results: dict[str, list[engine_analysis.SweepPoint]]
    breaking_points: dict[str, float | None]
    recommendation: engine_analysis.Recommendation
    target_rps: float
    capacity_plan: engine_analysis.CapacityPlan


@dataclass(frozen=True)
class GeneratedReport:
    """Metadata for a generated PDF report saved on disk."""

    report_id: str
    file_path: Path
    download_url: str


def compute_target_rps(scenario: Scenario) -> float:
    """Compute the scenario's peak nominal offered RPS for capacity planning."""
    resolved = default_params(scenario.pattern)
    resolved.update(scenario.pattern_params)
    duration = max(1, scenario.duration_s)

    if scenario.pattern == "constant":
        return max(0.0, float(resolved["rate"]))
    if scenario.pattern == "ramp":
        start_rate = float(resolved["start_rate"])
        end_rate = float(resolved["end_rate"])
        ramp_duration = float(resolved["duration_s"])
        if ramp_duration <= 0:
            return max(0.0, start_rate, end_rate)
        peak = max(
            start_rate + (end_rate - start_rate) * min(1.0, t / ramp_duration)
            for t in range(duration)
        )
        return max(0.0, round(peak, 2))
    if scenario.pattern == "spike":
        base_rate = float(resolved["base_rate"])
        peak_rate = float(resolved["peak_rate"])
        spike_at_s = int(resolved["spike_at_s"])
        spike_len_s = int(resolved["spike_len_s"])
        repeat_every_s = int(resolved["repeat_every_s"])
        has_spike = any(
            t >= spike_at_s
            and spike_len_s > 0
            and (
                (t - spike_at_s) < spike_len_s
                if repeat_every_s <= 0
                else ((t - spike_at_s) % repeat_every_s) < spike_len_s
            )
            for t in range(duration)
        )
        return max(0.0, max(base_rate, peak_rate) if has_spike else base_rate)

    base_rate = float(resolved["base_rate"])
    amplitude = float(resolved["amplitude"])
    period_s = float(resolved["period_s"])
    if period_s <= 0:
        return max(0.0, base_rate)
    peak = max(
        base_rate + amplitude * math.sin(2.0 * math.pi * t / period_s)
        for t in range(duration)
    )
    return max(0.0, round(peak, 2))


def build_sweep_levels(scenario: Scenario, target_rps: float) -> list[float]:
    """Construct 10 monotonically increasing load levels spanning capacity and peak demand."""
    total_capacity = sum(max(0.0, srv.capacity_rps) for srv in scenario.servers)
    reference_max = max(total_capacity * 1.15, target_rps * 1.05, 50.0)
    raw_step = reference_max / 10.0
    if raw_step >= 5.0:
        step = max(5.0, round(raw_step / 5.0) * 5.0)
    else:
        step = max(1.0, round(raw_step, 1))
    return [round(step * index, 2) for index in range(1, 11)]


def collect_report_data(
    scenario: Scenario,
    sla_p95_ms: float = DEFAULT_SLA_P95_MS,
    *,
    report_id: str | None = None,
    run_id: int | None = None,
    generated_at: datetime | None = None,
    sweep_seconds_per_level: int = DEFAULT_SWEEP_SECONDS_PER_LEVEL,
) -> ReportData:
    """Run engine analysis functions to compute all metrics needed for a PDF report."""
    if sla_p95_ms <= 0 or not math.isfinite(sla_p95_ms):
        raise ValueError("sla_p95_ms must be a finite positive number.")

    resolved_id = report_id or f"report-{uuid.uuid4().hex[:12]}"
    timestamp = generated_at or datetime.now().astimezone()
    comparison = engine_analysis.compare(scenario)
    target_rps = compute_target_rps(scenario)
    sweep_levels = build_sweep_levels(scenario, target_rps)
    sweep_results = engine_analysis.sweep(
        scenario,
        sweep_levels,
        seconds_per_level=sweep_seconds_per_level,
    )
    breaking_points = {
        algo_id: engine_analysis.breaking_point(sweep_results[algo_id])
        for algo_id in VALID_ALGORITHMS
    }
    recommendation = engine_analysis.recommend(scenario, "lowest_latency")
    template = (
        scenario.autoscale.template
        if scenario.autoscale.template.capacity_rps > 0
        else AutoscalePolicy().template
    )
    capacity = engine_analysis.capacity_plan(target_rps, template)

    return ReportData(
        report_id=resolved_id,
        scenario=scenario,
        sla_p95_ms=float(sla_p95_ms),
        generated_at=timestamp,
        run_id=run_id,
        comparison=comparison,
        sweep_levels=sweep_levels,
        sweep_results=sweep_results,
        breaking_points=breaking_points,
        recommendation=recommendation,
        target_rps=target_rps,
        capacity_plan=capacity,
    )


def render_p95_bar_chart(
    comparison: Mapping[str, RunSummary],
    sla_p95_ms: float,
) -> bytes:
    """Render a matplotlib bar chart comparing p95 latency per algorithm as PNG bytes."""
    fig = Figure(figsize=(7.2, 3.3), dpi=200)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)

    labels = [_SWEEP_SHORT_LABELS[algo] for algo in VALID_ALGORITHMS]
    values = [comparison[algo].p95_ms for algo in VALID_ALGORITHMS]
    bar_colors = [
        _DARK_BLUE_HEX if val <= sla_p95_ms else _FAIL_RED_HEX
        for val in values
    ]

    x_positions = list(range(len(VALID_ALGORITHMS)))
    bars = ax.bar(x_positions, values, width=0.55, color=bar_colors, zorder=3)
    ax.axhline(
        sla_p95_ms,
        color=_MEDIUM_BLUE_HEX,
        linestyle="--",
        linewidth=1.5,
        label=f"SLA Limit ({sla_p95_ms:g} ms)",
        zorder=4,
    )

    y_max = max(max(values, default=10.0), sla_p95_ms, 10.0) * 1.22
    ax.set_ylim(0, y_max)
    ax.set_xticks(x_positions)
    ax.set_xticklabels(labels, fontsize=9, color="#1F2937")
    ax.set_ylabel("p95 Latency (ms)", fontsize=9.5, color="#1F2937")
    ax.set_title(
        "p95 Latency Comparison by Algorithm",
        fontsize=11,
        fontweight="bold",
        color=_DARK_BLUE_HEX,
        pad=10,
    )
    ax.grid(axis="y", linestyle="--", alpha=0.35, zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper right", fontsize=8.5, frameon=True)

    offset = y_max * 0.025
    for bar, val in zip(bars, values):
        ax.text(
            bar.get_x() + bar.get_width() / 2.0,
            val + offset,
            f"{val:.1f} ms",
            ha="center",
            va="bottom",
            fontsize=8.5,
            fontweight="bold",
            color="#1F2937",
        )

    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=200, bbox_inches="tight")
    return buffer.getvalue()


def render_sweep_line_chart(
    sweep_results: Mapping[str, Sequence[engine_analysis.SweepPoint]],
    sla_p95_ms: float,
) -> bytes:
    """Render a matplotlib line chart of p95 across offered load levels for all 4 algorithms."""
    fig = Figure(figsize=(7.2, 3.5), dpi=200)
    FigureCanvasAgg(fig)
    ax = fig.add_subplot(111)

    max_y = 10.0
    for algo_id in VALID_ALGORITHMS:
        points = sweep_results[algo_id]
        xs = [pt.load_rps for pt in points]
        ys = [pt.p95_ms for pt in points]
        if ys:
            max_y = max(max_y, max(ys))
        line_color, marker = _ALGO_LINE_STYLES[algo_id]
        ax.plot(
            xs,
            ys,
            label=ALGORITHM_LABELS[algo_id],
            color=line_color,
            marker=marker,
            markersize=5,
            linewidth=2.0,
            zorder=3,
        )

    if sla_p95_ms <= max_y * 1.25:
        ax.axhline(
            sla_p95_ms,
            color="#4B5563",
            linestyle="--",
            linewidth=1.3,
            label=f"SLA Limit ({sla_p95_ms:g} ms)",
            zorder=2,
        )
        max_y = max(max_y, sla_p95_ms)

    ax.set_ylim(0, max_y * 1.12)
    ax.set_xlabel("Offered Load (RPS)", fontsize=9.5, color="#1F2937")
    ax.set_ylabel("p95 Latency (ms)", fontsize=9.5, color="#1F2937")
    ax.set_title(
        "Load Sweep: p95 Latency vs Offered Load",
        fontsize=11,
        fontweight="bold",
        color=_DARK_BLUE_HEX,
        pad=10,
    )
    ax.grid(True, linestyle="--", alpha=0.35, zorder=0)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.legend(loc="upper left", fontsize=8.2, frameon=True)

    fig.tight_layout()
    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=200, bbox_inches="tight")
    return buffer.getvalue()


def _build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "title_white": ParagraphStyle(
            "TitleWhite",
            parent=base["Title"],
            fontName="Helvetica-Bold",
            fontSize=24,
            leading=30,
            textColor=WHITE,
            alignment=TA_LEFT,
            spaceAfter=6,
        ),
        "title_sub_white": ParagraphStyle(
            "TitleSubWhite",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=11,
            leading=15,
            textColor=colors.HexColor("#DCE7F5"),
            alignment=TA_LEFT,
        ),
        "section_heading": ParagraphStyle(
            "SectionHeading",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=11.5,
            leading=15,
            textColor=WHITE,
            alignment=TA_LEFT,
            spaceBefore=0,
            spaceAfter=0,
        ),
        "table_header": ParagraphStyle(
            "TableHeader",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9,
            leading=12,
            textColor=WHITE,
            alignment=TA_LEFT,
        ),
        "body": ParagraphStyle(
            "ReportBody",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=9.5,
            leading=13.5,
            textColor=TEXT_DARK,
        ),
        "body_bold": ParagraphStyle(
            "ReportBodyBold",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.5,
            leading=13.5,
            textColor=TEXT_DARK,
        ),
        "muted": ParagraphStyle(
            "ReportMuted",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.5,
            leading=12,
            textColor=TEXT_MUTED,
        ),
        "callout_title": ParagraphStyle(
            "CalloutTitle",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=10.5,
            leading=14,
            textColor=DARK_BLUE,
            spaceAfter=4,
        ),
        "callout_body": ParagraphStyle(
            "CalloutBody",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=10,
            leading=14.5,
            textColor=TEXT_DARK,
        ),
    }


def _heading_banner(
    title: str,
    width: float,
    styles: Mapping[str, ParagraphStyle],
) -> Table:
    banner = Table([[Paragraph(escape(title), styles["section_heading"])]], colWidths=[width])
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), DARK_BLUE),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        )
    )
    return banner


def _scaled_image(png_bytes: bytes, max_width: float) -> Image:
    reader = ImageReader(io.BytesIO(png_bytes))
    px_width, px_height = reader.getSize()
    aspect = px_height / px_width if px_width > 0 else 0.5
    return Image(io.BytesIO(png_bytes), width=max_width, height=max_width * aspect)


def _format_pattern_summary(scenario: Scenario) -> str:
    resolved = default_params(scenario.pattern)
    resolved.update(scenario.pattern_params)
    params_str = ", ".join(f"{key}={value}" for key, value in resolved.items())
    return f"{scenario.pattern} ({params_str})"


def _format_failures_summary(scenario: Scenario) -> str:
    if not scenario.failures:
        return "None"
    parts = [
        f"{event.kind} {event.server_id} @ {event.at_s}s"
        for event in scenario.failures
    ]
    return "; ".join(parts)


def _build_title_page(
    data: ReportData,
    width: float,
    styles: Mapping[str, ParagraphStyle],
) -> list[Flowable]:
    scenario = data.scenario
    date_text = data.generated_at.strftime("%Y-%m-%d %H:%M %Z").strip()
    source_text = (
        f"Run #{data.run_id}" if data.run_id is not None else "Scenario Configuration"
    )

    hero = Table(
        [
            [Paragraph("Load Lens Report", styles["title_white"])],
            [
                Paragraph(
                    "Deterministic Load Balancing Simulation, Sweep &amp; Capacity Analysis",
                    styles["title_sub_white"],
                )
            ],
        ],
        colWidths=[width],
    )
    hero.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), DARK_BLUE),
                ("TOPPADDING", (0, 0), (0, 0), 26),
                ("BOTTOMPADDING", (0, 0), (0, 0), 4),
                ("TOPPADDING", (0, 1), (0, 1), 0),
                ("BOTTOMPADDING", (0, 1), (0, 1), 24),
                ("LEFTPADDING", (0, 0), (-1, -1), 18),
                ("RIGHTPADDING", (0, 0), (-1, -1), 18),
            ]
        )
    )

    overview_rows = [
        [
            Paragraph("Report Metadata", styles["table_header"]),
            Paragraph("", styles["table_header"]),
        ],
        [
            Paragraph("<b>Scenario Name</b>", styles["body_bold"]),
            Paragraph(escape(scenario.name), styles["body"]),
        ],
        [
            Paragraph("<b>Report Date</b>", styles["body_bold"]),
            Paragraph(escape(date_text), styles["body"]),
        ],
        [
            Paragraph("<b>SLA Target (p95)</b>", styles["body_bold"]),
            Paragraph(f"&lt;= {data.sla_p95_ms:.1f} ms", styles["body"]),
        ],
        [
            Paragraph("<b>Source</b>", styles["body_bold"]),
            Paragraph(escape(source_text), styles["body"]),
        ],
        [
            Paragraph("<b>Duration &amp; Seed</b>", styles["body_bold"]),
            Paragraph(f"{scenario.duration_s}s (seed={scenario.seed})", styles["body"]),
        ],
        [
            Paragraph("<b>Report ID</b>", styles["body_bold"]),
            Paragraph(escape(data.report_id), styles["body"]),
        ],
    ]
    overview = Table(overview_rows, colWidths=[165, width - 165])
    overview.setStyle(
        TableStyle(
            [
                ("SPAN", (0, 0), (1, 0)),
                ("BACKGROUND", (0, 0), (1, 0), DARK_BLUE),
                ("BACKGROUND", (0, 1), (-1, -1), WHITE),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, LIGHT_BLUE]),
                ("GRID", (0, 0), (-1, -1), 0.6, BORDER_BLUE),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )

    return [
        Spacer(1, 0.9 * inch),
        hero,
        Spacer(1, 0.35 * inch),
        overview,
        Spacer(1, 0.35 * inch),
        Paragraph(
            "This report compares all four load balancing algorithms "
            "(Round Robin, Weighted Round Robin, Least Connections, and Random) "
            "using deterministic engine simulations and capacity analysis.",
            styles["muted"],
        ),
        PageBreak(),
    ]


def _build_scenario_section(
    data: ReportData,
    width: float,
    styles: Mapping[str, ParagraphStyle],
) -> list[Flowable]:
    scenario = data.scenario
    total_cap = sum(srv.capacity_rps for srv in scenario.servers)

    settings_rows = [
        [
            Paragraph("Setting", styles["table_header"]),
            Paragraph("Configured Value", styles["table_header"]),
        ],
        [
            Paragraph("Scenario Name", styles["body_bold"]),
            Paragraph(escape(scenario.name), styles["body"]),
        ],
        [
            Paragraph("Traffic Pattern", styles["body_bold"]),
            Paragraph(escape(_format_pattern_summary(scenario)), styles["body"]),
        ],
        [
            Paragraph("Duration &amp; Seed", styles["body_bold"]),
            Paragraph(f"{scenario.duration_s}s, seed={scenario.seed}", styles["body"]),
        ],
        [
            Paragraph("Health Check Settings", styles["body_bold"]),
            Paragraph(
                f"Interval: {scenario.health_interval_s}s | "
                f"Unhealthy threshold: {scenario.health_threshold} consecutive failures",
                styles["body"],
            ),
        ],
        [
            Paragraph("Servers Summary", styles["body_bold"]),
            Paragraph(
                f"{len(scenario.servers)} servers | Total capacity: {total_cap:g} RPS | "
                f"Sticky sessions: {'enabled' if scenario.sticky_sessions else 'disabled'} | "
                f"Autoscale: {'enabled' if scenario.autoscale.enabled else 'disabled'}",
                styles["body"],
            ),
        ],
        [
            Paragraph("Scheduled Failures", styles["body_bold"]),
            Paragraph(escape(_format_failures_summary(scenario)), styles["body"]),
        ],
    ]
    settings_table = Table(settings_rows, colWidths=[165, width - 165])
    settings_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), MEDIUM_BLUE),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, LIGHT_BLUE]),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_BLUE),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )

    server_rows = [
        [
            Paragraph("Server ID", styles["table_header"]),
            Paragraph("Name", styles["table_header"]),
            Paragraph("Capacity (RPS)", styles["table_header"]),
            Paragraph("Weight", styles["table_header"]),
            Paragraph("Base Latency", styles["table_header"]),
            Paragraph("Max Queue", styles["table_header"]),
        ]
    ]
    for srv in scenario.servers:
        server_rows.append(
            [
                Paragraph(escape(srv.id), styles["body"]),
                Paragraph(escape(srv.name), styles["body"]),
                Paragraph(f"{srv.capacity_rps:g}", styles["body"]),
                Paragraph(f"{srv.weight}", styles["body"]),
                Paragraph(f"{srv.base_latency_ms:g} ms", styles["body"]),
                Paragraph(f"{srv.max_queue_seconds:g} s", styles["body"]),
            ]
        )

    server_table = Table(
        server_rows,
        colWidths=[80, 126, 85, 55, 85, 85],
        repeatRows=1,
    )
    server_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), DARK_BLUE),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [WHITE, LIGHT_BLUE]),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_BLUE),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )

    return [
        _heading_banner("1. Scenario Settings", width, styles),
        Spacer(1, 8),
        settings_table,
        Spacer(1, 8),
        server_table,
        Spacer(1, 16),
    ]


def _build_results_section(
    data: ReportData,
    width: float,
    styles: Mapping[str, ParagraphStyle],
) -> list[Flowable]:
    rows = [
        [
            Paragraph("Algorithm", styles["table_header"]),
            Paragraph("p95 Latency", styles["table_header"]),
            Paragraph("Peak p95", styles["table_header"]),
            Paragraph("Error Rate", styles["table_header"]),
            Paragraph("Fairness", styles["table_header"]),
            Paragraph("SLA Pass/Fail", styles["table_header"]),
        ]
    ]
    status_styles: list[tuple[Any, ...]] = []

    for row_index, algo_id in enumerate(VALID_ALGORITHMS, start=1):
        summary = data.comparison[algo_id]
        passed = summary.p95_ms <= data.sla_p95_ms
        status_label = "PASS" if passed else "FAIL"
        status_color = PASS_GREEN if passed else FAIL_RED
        status_bg = PASS_BG if passed else FAIL_BG
        status_style = ParagraphStyle(
            f"SlaStatus_{algo_id}",
            parent=styles["body_bold"],
            textColor=status_color,
        )
        rows.append(
            [
                Paragraph(escape(ALGORITHM_LABELS[algo_id]), styles["body_bold"]),
                Paragraph(f"{summary.p95_ms:.1f} ms", styles["body"]),
                Paragraph(f"{summary.peak_p95_ms:.1f} ms", styles["body"]),
                Paragraph(f"{summary.error_rate * 100:.2f}%", styles["body"]),
                Paragraph(f"{summary.avg_fairness:.3f}", styles["body"]),
                Paragraph(status_label, status_style),
            ]
        )
        status_styles.append(("BACKGROUND", (5, row_index), (5, row_index), status_bg))

    table = Table(rows, colWidths=[136, 80, 78, 74, 68, 80])
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), DARK_BLUE),
                ("ROWBACKGROUNDS", (0, 1), (4, -1), [WHITE, LIGHT_BLUE]),
                ("GRID", (0, 0), (-1, -1), 0.5, BORDER_BLUE),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                *status_styles,
            ]
        )
    )

    subtitle = Paragraph(
        f"Evaluated against SLA target p95 &lt;= {data.sla_p95_ms:.1f} ms.",
        styles["muted"],
    )
    return [
        KeepTogether(
            [
                _heading_banner("2. Algorithm Comparison Results", width, styles),
                Spacer(1, 6),
                subtitle,
                Spacer(1, 6),
                table,
                Spacer(1, 16),
            ]
        )
    ]


def _build_bar_chart_section(
    data: ReportData,
    width: float,
    styles: Mapping[str, ParagraphStyle],
) -> list[Flowable]:
    png_bytes = render_p95_bar_chart(data.comparison, data.sla_p95_ms)
    chart_image = _scaled_image(png_bytes, width)
    return [
        KeepTogether(
            [
                _heading_banner("3. p95 Latency per Algorithm", width, styles),
                Spacer(1, 8),
                chart_image,
                Spacer(1, 16),
            ]
        )
    ]


def _build_sweep_chart_section(
    data: ReportData,
    width: float,
    styles: Mapping[str, ParagraphStyle],
) -> list[Flowable]:
    png_bytes = render_sweep_line_chart(data.sweep_results, data.sla_p95_ms)
    chart_image = _scaled_image(png_bytes, width)
    bp_parts = []
    for algo_id in VALID_ALGORITHMS:
        bp = data.breaking_points[algo_id]
        bp_text = f"{bp:g} RPS" if bp is not None else "none in range"
        bp_parts.append(f"{ALGORITHM_LABELS[algo_id]}: {bp_text}")
    caption = Paragraph(
        escape(
            f"Swept {data.sweep_levels[0]:g} to {data.sweep_levels[-1]:g} RPS. "
            f"Breaking points (p95 > 500 ms or error rate > 1%): "
            + " | ".join(bp_parts)
        ),
        styles["muted"],
    )
    return [
        KeepTogether(
            [
                _heading_banner("4. Load Sweep Across 4 Algorithms", width, styles),
                Spacer(1, 8),
                chart_image,
                Spacer(1, 4),
                caption,
                Spacer(1, 16),
            ]
        )
    ]


def _build_recommendation_section(
    data: ReportData,
    width: float,
    styles: Mapping[str, ParagraphStyle],
) -> list[Flowable]:
    best_id = data.recommendation.best_algorithm
    best_label = ALGORITHM_LABELS.get(best_id, best_id)
    reason = data.recommendation.reason.strip()
    if reason and not reason.endswith("."):
        reason = f"{reason}."

    callout = Table(
        [
            [
                Paragraph(
                    escape(f"Recommended Algorithm: {best_label} ({best_id})"),
                    styles["callout_title"],
                )
            ],
            [Paragraph(escape(reason), styles["callout_body"])],
        ],
        colWidths=[width],
    )
    callout.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BLUE),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_BLUE),
                ("LINEBEFORE", (0, 0), (0, -1), 4, DARK_BLUE),
                ("TOPPADDING", (0, 0), (0, 0), 9),
                ("BOTTOMPADDING", (0, 0), (0, 0), 2),
                ("TOPPADDING", (0, 1), (0, 1), 2),
                ("BOTTOMPADDING", (0, 1), (0, 1), 9),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ]
        )
    )
    return [
        KeepTogether(
            [
                _heading_banner("5. Recommendation", width, styles),
                Spacer(1, 8),
                callout,
                Spacer(1, 16),
            ]
        )
    ]


def _build_capacity_section(
    data: ReportData,
    width: float,
    styles: Mapping[str, ParagraphStyle],
) -> list[Flowable]:
    plan = data.capacity_plan
    callout = Table(
        [
            [Paragraph(escape(plan.explanation), styles["callout_body"])],
            [
                Paragraph(
                    escape(
                        f"Peak scenario demand: {data.target_rps:g} RPS | "
                        f"Template server capacity: {plan.server_capacity_rps:g} RPS | "
                        f"Target utilization: {plan.target_utilization * 100:g}%"
                    ),
                    styles["muted"],
                )
            ],
        ],
        colWidths=[width],
    )
    callout.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BLUE),
                ("BOX", (0, 0), (-1, -1), 0.75, BORDER_BLUE),
                ("LINEBEFORE", (0, 0), (0, -1), 4, DARK_BLUE),
                ("TOPPADDING", (0, 0), (0, 0), 9),
                ("BOTTOMPADDING", (0, 0), (0, 0), 3),
                ("TOPPADDING", (0, 1), (0, 1), 0),
                ("BOTTOMPADDING", (0, 1), (0, 1), 9),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ]
        )
    )
    return [
        KeepTogether(
            [
                _heading_banner("6. Capacity Plan", width, styles),
                Spacer(1, 8),
                callout,
            ]
        )
    ]


def _draw_page_footer(canvas: Any, doc: SimpleDocTemplate) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.setFillColor(TEXT_MUTED)
    canvas.drawString(doc.leftMargin, 26, "Load Lens Report")
    canvas.drawRightString(
        letter[0] - doc.rightMargin,
        26,
        f"Page {doc.page}",
    )
    canvas.restoreState()


def build_report_pdf(data: ReportData, output_path: Path) -> Path:
    """Build and write the complete PDF report for ReportData to output_path."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=letter,
        leftMargin=48,
        rightMargin=48,
        topMargin=44,
        bottomMargin=48,
        title=f"Load Lens Report - {data.scenario.name}",
        author="Load Lens",
    )
    styles = _build_styles()
    content_width = letter[0] - doc.leftMargin - doc.rightMargin

    story: list[Flowable] = []
    story.extend(_build_title_page(data, content_width, styles))
    story.extend(_build_scenario_section(data, content_width, styles))
    story.extend(_build_results_section(data, content_width, styles))
    story.extend(_build_bar_chart_section(data, content_width, styles))
    story.extend(_build_sweep_chart_section(data, content_width, styles))
    story.extend(_build_recommendation_section(data, content_width, styles))
    story.extend(_build_capacity_section(data, content_width, styles))

    doc.build(
        story,
        onFirstPage=_draw_page_footer,
        onLaterPages=_draw_page_footer,
    )
    return output_path


def generate_report(
    scenario: Scenario,
    sla_p95_ms: float = DEFAULT_SLA_P95_MS,
    *,
    output_dir: Path | None = None,
    report_id: str | None = None,
    run_id: int | None = None,
) -> GeneratedReport:
    """Compute analysis data, render charts and PDF, and save to backend/reports_output."""
    target_dir = output_dir or get_settings().reports_dir
    data = collect_report_data(
        scenario,
        sla_p95_ms=sla_p95_ms,
        report_id=report_id,
        run_id=run_id,
    )
    pdf_path = target_dir / f"{data.report_id}.pdf"
    build_report_pdf(data, pdf_path)
    return GeneratedReport(
        report_id=data.report_id,
        file_path=pdf_path,
        download_url=f"/reports/{data.report_id}/download",
    )


def resolve_report_path(
    report_id: str,
    output_dir: Path | None = None,
) -> Path | None:
    """Resolve a validated report_id to an existing PDF path inside output_dir."""
    if not _SAFE_REPORT_ID_RE.fullmatch(report_id):
        return None
    base_dir = (output_dir or get_settings().reports_dir).resolve()
    candidate = (base_dir / f"{report_id}.pdf").resolve()
    if candidate.parent != base_dir or not candidate.is_file():
        return None
    return candidate
