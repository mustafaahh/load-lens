from __future__ import annotations

import re
import tempfile
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from reportlab.pdfbase.pdfutils import asciiBase85Decode
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.db import build_engine, create_tables, get_db
from app.main import app
from app.reports import (
    ALGORITHM_LABELS,
    build_report_pdf,
    build_sweep_levels,
    collect_report_data,
    compute_target_rps,
    generate_report,
    render_p95_bar_chart,
    render_sweep_line_chart,
    resolve_report_path,
)
from app.seed import build_default_scenarios, seed_default_scenarios
from loadlens import analysis as engine_analysis
from loadlens.models import VALID_ALGORITHMS, Scenario, ServerConfig


def _isolated_client() -> tuple[
    TestClient,
    sessionmaker[Session],
    Any,
    tempfile.TemporaryDirectory[str],
]:
    tmpdir = tempfile.TemporaryDirectory()
    db_path = Path(tmpdir.name) / "reports_test.db"
    test_engine = build_engine(f"sqlite:///{db_path.as_posix()}")
    create_tables(test_engine)
    TestingSession = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    with TestingSession() as session:
        seed_default_scenarios(session)

    def _override_get_db() -> Iterator[Session]:
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app), TestingSession, test_engine, tmpdir


def _sample_scenario(duration_s: int = 12) -> Scenario:
    return Scenario(
        name="Reports Verification Scenario",
        servers=[
            ServerConfig(id="srv-01", name="Primary", capacity_rps=120.0, weight=3),
            ServerConfig(id="srv-02", name="Secondary", capacity_rps=80.0, weight=2),
            ServerConfig(id="srv-03", name="Burst", capacity_rps=40.0, weight=1),
        ],
        pattern="wave",
        pattern_params={"base_rate": 160, "amplitude": 60, "period_s": 12},
        algorithm="least_connections",
        duration_s=duration_s,
        seed=42,
        health_interval_s=2,
        health_threshold=3,
    )


def _decode_pdf_content_streams(pdf_bytes: bytes) -> list[str]:
    matches = re.findall(
        rb"<<(.*?)>>\s*stream\r?\n(.*?)endstream",
        pdf_bytes,
        flags=re.S,
    )
    streams: list[str] = []
    for header, body in matches:
        if b"/Subtype /Image" in header or b"/FlateDecode" not in header:
            continue
        compressed = asciiBase85Decode(body) if b"/ASCII85Decode" in header else body
        streams.append(zlib.decompress(compressed).decode("latin1", errors="ignore"))
    return streams


def _extract_pdf_text_by_page(pdf_bytes: bytes) -> list[str]:
    page_texts: list[str] = []
    for stream in _decode_pdf_content_streams(pdf_bytes):
        tokens = re.findall(r"\(((?:\\.|[^()])*)\)\s*Tj", stream)
        unescaped = [
            tok.replace(r"\(", "(").replace(r"\)", ")").replace(r"\\", "\\")
            for tok in tokens
        ]
        page_texts.append(re.sub(r"\s+", " ", " ".join(unescaped)).strip())
    return page_texts


def test_compute_target_rps_and_sweep_levels() -> None:
    constant_sc = _sample_scenario()
    constant_sc.pattern = "constant"
    constant_sc.pattern_params = {"rate": 175}
    assert compute_target_rps(constant_sc) == 175.0

    ramp_sc = _sample_scenario(duration_s=11)
    ramp_sc.pattern = "ramp"
    ramp_sc.pattern_params = {"start_rate": 50, "end_rate": 250, "duration_s": 10}
    assert compute_target_rps(ramp_sc) == 250.0

    spike_sc = _sample_scenario(duration_s=30)
    spike_sc.pattern = "spike"
    spike_sc.pattern_params = {
        "base_rate": 100,
        "peak_rate": 320,
        "spike_at_s": 10,
        "spike_len_s": 5,
        "repeat_every_s": 40,
    }
    assert compute_target_rps(spike_sc) == 320.0

    wave_sc = _sample_scenario(duration_s=12)
    assert compute_target_rps(wave_sc) == 220.0

    levels = build_sweep_levels(wave_sc, 220.0)
    assert len(levels) == 10
    assert all(level > 0 for level in levels)
    assert levels == sorted(levels)


def test_report_data_charts_and_pdf_order_and_colors() -> None:
    scenario = _sample_scenario(duration_s=12)
    sla_p95_ms = 120.0

    data = collect_report_data(
        scenario,
        sla_p95_ms=sla_p95_ms,
        report_id="unit-check",
        sweep_seconds_per_level=5,
    )

    expected_compare = engine_analysis.compare(scenario)
    assert data.comparison == expected_compare

    expected_rec = engine_analysis.recommend(scenario, "lowest_latency")
    assert data.recommendation.best_algorithm == expected_rec.best_algorithm
    assert data.recommendation.reason == expected_rec.reason

    expected_cap = engine_analysis.capacity_plan(
        data.target_rps,
        scenario.autoscale.template,
    )
    assert data.capacity_plan == expected_cap

    bar_png = render_p95_bar_chart(data.comparison, sla_p95_ms)
    sweep_png = render_sweep_line_chart(data.sweep_results, sla_p95_ms)
    assert bar_png.startswith(b"\x89PNG")
    assert sweep_png.startswith(b"\x89PNG")

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        pdf_path = tmp_path / "unit-check.pdf"
        build_report_pdf(data, pdf_path)
        pdf_bytes = pdf_path.read_bytes()

        assert pdf_bytes.startswith(b"%PDF")
        assert len(pdf_bytes) > 10 * 1024
        assert pdf_bytes.count(b"/Subtype /Image") >= 2

        streams = _decode_pdf_content_streams(pdf_bytes)
        joined_streams = "\n".join(streams)
        # Dark blue (#0F2C59 -> .058824 .172549 .34902) and white (1 1 1) heading colors.
        assert ".058824 .172549 .34902 rg" in joined_streams
        assert "1 1 1 rg" in joined_streams

        pages_text = _extract_pdf_text_by_page(pdf_bytes)
        assert len(pages_text) >= 2

        # Page 1 is the title page containing Load Lens Report, scenario name, and date.
        title_page_text = pages_text[0]
        assert "Load Lens Report" in title_page_text
        assert scenario.name in title_page_text
        assert data.generated_at.strftime("%Y-%m-%d") in title_page_text

        # Subsequent pages contain all required sections in exact order.
        body_text = re.sub(r"\s+", " ", " ".join(pages_text[1:])).strip()
        expected_markers = [
            "1. Scenario Settings",
            "Traffic Pattern",
            "Health Check Settings",
            "srv-01",
            "2. Algorithm Comparison Results",
            ALGORITHM_LABELS["round_robin"],
            ALGORITHM_LABELS["weighted_round_robin"],
            ALGORITHM_LABELS["least_connections"],
            ALGORITHM_LABELS["random"],
            "3. p95 Latency per Algorithm",
            "4. Load Sweep Across 4 Algorithms",
            "5. Recommendation",
            data.recommendation.reason,
            "6. Capacity Plan",
            data.capacity_plan.explanation,
        ]
        last_pos = -1
        for marker in expected_markers:
            pos = body_text.find(marker, last_pos + 1)
            assert pos != -1, f"Missing or out-of-order marker in PDF body: {marker!r}"
            last_pos = pos

        # Compare numbers in PDF match engine compare() output.
        for algo_id in VALID_ALGORITHMS:
            summary = data.comparison[algo_id]
            assert f"{summary.p95_ms:.1f} ms" in body_text
            assert f"{summary.error_rate * 100:.2f}%" in body_text
            assert f"{summary.avg_fairness:.3f}" in body_text

        # Safe path resolution blocks traversal attempts.
        assert resolve_report_path("unit-check", output_dir=tmp_path) == pdf_path.resolve()
        assert resolve_report_path("../unit-check", output_dir=tmp_path) is None
        assert resolve_report_path("missing-id", output_dir=tmp_path) is None


def test_generate_report_writes_pdf_to_reports_output() -> None:
    scenario = build_default_scenarios()[0]
    scenario.duration_s = 15
    with tempfile.TemporaryDirectory() as tmpdir:
        generated = generate_report(
            scenario,
            sla_p95_ms=200.0,
            output_dir=Path(tmpdir),
            report_id="direct-gen",
        )
        assert generated.report_id == "direct-gen"
        assert generated.download_url == "/reports/direct-gen/download"
        assert generated.file_path.is_file()
        raw = generated.file_path.read_bytes()
        assert raw.startswith(b"%PDF")
        assert len(raw) > 10 * 1024


def test_reports_endpoint_with_scenario_config_and_download() -> None:
    scenario_cfg = build_default_scenarios()[0].to_dict()
    scenario_cfg["duration_s"] = 15
    created_files: list[Path] = []

    try:
        with TestClient(app) as client:
            resp = client.post(
                "/reports",
                json={"scenario": scenario_cfg, "sla_p95_ms": 150.0},
            )
            assert resp.status_code == 200
            body = resp.json()
            report_id = body["report_id"]
            download_url = body["download_url"]
            assert download_url == f"/reports/{report_id}/download"

            saved_path = get_settings().reports_dir / f"{report_id}.pdf"
            created_files.append(saved_path)
            assert saved_path.is_file()

            dl_resp = client.get(download_url)
            assert dl_resp.status_code == 200
            assert dl_resp.headers["content-type"] == "application/pdf"
            assert dl_resp.content.startswith(b"%PDF")
            assert len(dl_resp.content) > 10 * 1024

            # Also accepts flat scenario payload with sla_p95_ms.
            flat_resp = client.post(
                "/reports",
                json={**scenario_cfg, "sla_p95_ms": 250.0},
            )
            assert flat_resp.status_code == 200
            flat_id = flat_resp.json()["report_id"]
            created_files.append(get_settings().reports_dir / f"{flat_id}.pdf")
            flat_dl = client.get(flat_resp.json()["download_url"])
            assert flat_dl.status_code == 200
            assert flat_dl.content.startswith(b"%PDF")
            assert len(flat_dl.content) > 10 * 1024
    finally:
        for file_path in created_files:
            file_path.unlink(missing_ok=True)


def test_reports_endpoint_with_run_id_and_error_handling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with tempfile.TemporaryDirectory() as reports_tmp:
        reports_dir = Path(reports_tmp) / "reports_output"
        monkeypatch.setenv("LOADLENS_REPORTS_DIR", str(reports_dir))

        client, _session_cls, test_engine, tmpdir = _isolated_client()
        try:
            inline_cfg = _sample_scenario(duration_s=10).to_dict()
            run_resp = client.post("/runs", json={"config": inline_cfg})
            assert run_resp.status_code == 201
            run_id = run_resp.json()["id"]

            report_resp = client.post(
                "/reports",
                json={"run_id": run_id, "sla_p95_ms": 200.0},
            )
            assert report_resp.status_code == 200
            body = report_resp.json()
            assert body["download_url"] == f"/reports/{body['report_id']}/download"
            assert (reports_dir / f"{body['report_id']}.pdf").is_file()

            dl_resp = client.get(body["download_url"])
            assert dl_resp.status_code == 200
            assert dl_resp.headers["content-type"] == "application/pdf"
            assert dl_resp.content.startswith(b"%PDF")
            assert len(dl_resp.content) > 10 * 1024

            pages = _extract_pdf_text_by_page(dl_resp.content)
            assert f"Run #{run_id}" in pages[0]
            assert inline_cfg["name"] in pages[0]

            # Missing run_id -> 404
            missing_run = client.post(
                "/reports",
                json={"run_id": 99999, "sla_p95_ms": 200.0},
            )
            assert missing_run.status_code == 404

            # Missing or unsafe report_id -> 404
            assert client.get("/reports/nonexistent-report/download").status_code == 404
            assert client.get("/reports/bad.id/download").status_code == 404

            # Validation failures -> 422
            assert client.post("/reports", json={}).status_code == 422
            assert (
                client.post(
                    "/reports",
                    json={"run_id": run_id, "scenario": inline_cfg},
                ).status_code
                == 422
            )
            assert (
                client.post(
                    "/reports",
                    json={"run_id": run_id, "sla_p95_ms": 0},
                ).status_code
                == 422
            )
        finally:
            app.dependency_overrides.clear()
            test_engine.dispose()
            tmpdir.cleanup()
