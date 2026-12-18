"""End-to-end CLI path: generate -> import -> report (the demo walkthrough)."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import Engine, text
from typer.testing import CliRunner

from datapulse.cli import app
from datapulse.config import Settings

runner = CliRunner()


def test_full_cli_path(
    settings: Settings,
    importer_engine: Engine,
    monkeypatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("DATAPULSE_IMPORTER_URL", settings.importer_url)
    monkeypatch.setenv("DATAPULSE_REPORT_URL", settings.report_url or "")
    csv_path = tmp_path / "cli.csv"

    generated = runner.invoke(
        app,
        [
            "generate",
            "--seed",
            "42",
            "--lines",
            "40",
            "--invalid",
            "3",
            "--duplicates",
            "2",
            "--out",
            str(csv_path),
        ],
    )
    assert generated.exit_code == 0, generated.output
    assert "expected: accepted 40" in generated.stdout
    assert csv_path.exists()

    imported = runner.invoke(app, ["import", str(csv_path)])
    assert imported.exit_code == 0, imported.output
    assert "run 1: COMPLETED" in imported.stdout
    assert "accepted=40" in imported.stdout
    assert "rejected=3" in imported.stdout

    as_json = runner.invoke(app, ["import", str(csv_path), "--json"])
    assert as_json.exit_code == 0
    assert '"skipped": true' in as_json.stdout

    reported = runner.invoke(app, ["report", "--from", "2026-01-01", "--to", "2026-01-31"])
    assert reported.exit_code == 0, reported.output
    assert "Daily totals" in reported.stdout
    assert "Top products" in reported.stdout
    assert "Formula:" in reported.stdout

    exported = tmp_path / "report.json"
    exported_run = runner.invoke(
        app,
        [
            "report",
            "--from",
            "2026-01-01",
            "--to",
            "2026-01-31",
            "--format",
            "json",
            "--export",
            str(exported),
        ],
    )
    assert exported_run.exit_code == 0, exported_run.output
    assert exported.exists()
    assert '"net_revenue"' in exported.read_text(encoding="utf-8")

    with importer_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM sales_lines")).scalar() == 40


def test_import_failure_exits_nonzero(
    settings: Settings, monkeypatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("DATAPULSE_IMPORTER_URL", settings.importer_url)
    monkeypatch.setenv("DATAPULSE_REPORT_URL", settings.report_url or "")
    broken = tmp_path / "broken.csv"
    broken.write_text("transaction_id,line_id\nT1,L1\n", encoding="utf-8")

    result = runner.invoke(app, ["import", str(broken)])
    assert result.exit_code == 1
    assert "E_HEADER_MISSING_COLUMNS" in result.output


def test_missing_configuration_is_reported(monkeypatch) -> None:
    monkeypatch.delenv("DATAPULSE_IMPORTER_URL", raising=False)
    result = runner.invoke(app, ["ping"])
    assert result.exit_code == 1
    assert "DATAPULSE_IMPORTER_URL" in result.output


def test_ping_reports_the_server_version(settings: Settings, monkeypatch) -> None:
    monkeypatch.setenv("DATAPULSE_IMPORTER_URL", settings.importer_url)
    result = runner.invoke(app, ["ping"])
    assert result.exit_code == 0
    assert "ok: PostgreSQL" in result.stdout
