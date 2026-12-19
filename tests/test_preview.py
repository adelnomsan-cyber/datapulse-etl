"""Dry run (``datapulse check``) - the prediction must equal the real import."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from datapulse.cli import app
from datapulse.generate import FixtureSpec, generate_fixture
from datapulse.preview import preview_csv

runner = CliRunner()

HEADER = "transaction_id,line_id,store_id,product_id,sold_at,quantity,unit_price,discount\n"
GOOD = "TX1,L01,S001,P001,2026-01-05T10:00:00+02:00,2,10.00,1.00\n"


def test_preview_matches_the_fixture_manifest(tmp_path: Path) -> None:
    """The dry run agrees with the manifest the generator computes independently."""
    spec = FixtureSpec(seed=42, lines=40, invalid=3, duplicates=2, out_csv=tmp_path / "sample.csv")
    generate_fixture(spec)
    manifest = json.loads(spec.manifest_path().read_text(encoding="utf-8"))["expected"]

    result = preview_csv(spec.out_csv.read_text(encoding="utf-8"))

    assert result.importable is True
    assert result.source_rows == 45
    assert result.accepted == manifest["accepted"] == 40
    assert result.duplicate == manifest["duplicate"] == 2
    assert result.rejected == manifest["rejected"] == 3
    assert result.conflict == 0
    assert str(result.net_revenue) == manifest["net_revenue"]
    assert result.transaction_count == manifest["transaction_count"]
    assert {row["sales_date"]: row["net_revenue"] for row in result.daily} == (
        manifest["by_utc_date"]
    )
    assert {row["code"]: row["occurrences"] for row in result.rejection_counts} == (
        manifest["rejected_codes"]
    )
    assert result.top_products[0]["product_id"] == manifest["top_products"][0]["product_id"]


def test_preview_reports_the_line_number_and_reason(tmp_path: Path) -> None:
    text = HEADER + GOOD + "TX2,L01,S999,P001,2026-01-05T10:00:00+02:00,1,5.00,0.00\n"
    result = preview_csv(text)

    assert result.rejected == 1
    assert result.rejections[0].row_number == 3  # header is line 1
    assert result.rejections[0].code == "E_UNKNOWN_STORE"
    assert result.rejections[0].field == "store_id"


def test_preview_classifies_duplicates_and_conflicts() -> None:
    text = (
        HEADER
        + GOOD
        + GOOD  # same payload -> duplicate
        + "TX1,L01,S001,P001,2026-01-05T10:00:00+02:00,3,10.00,1.00\n"  # conflict
    )
    result = preview_csv(text)

    assert (result.accepted, result.duplicate, result.conflict) == (1, 1, 1)
    assert result.accepted + result.duplicate + result.conflict + result.rejected == 3


def test_preview_refuses_a_bad_header() -> None:
    result = preview_csv("transaction_id,line_id\nTX1,L01\n")

    assert result.importable is False
    assert result.fatal is not None and result.fatal.startswith("E_HEADER_MISSING_COLUMNS")


def test_preview_refuses_a_record_with_the_wrong_field_count() -> None:
    result = preview_csv(HEADER + GOOD + "TX2,L01,S001,P001,2026-01-05T10:00:00+02:00,1,5.00\n")

    assert result.importable is False
    assert result.fatal is not None and "expected 8" in result.fatal


def test_preview_refuses_an_empty_file() -> None:
    result = preview_csv("")

    assert result.importable is False
    assert result.fatal == "malformed CSV: the file is empty"


def test_preview_honours_the_row_and_parse_error_caps() -> None:
    rows = "".join(GOOD.replace("TX1", f"TX{index}") for index in range(5))
    assert preview_csv(HEADER + rows, max_rows=5).accepted == 5
    assert preview_csv(HEADER + rows, max_rows=4).importable is False

    bad = "TX9,L01,S999,P001,2026-01-05T10:00:00+02:00,1,5.00,0.00\n"
    assert preview_csv(HEADER + bad * 2, max_parse_errors=2).importable is True
    assert preview_csv(HEADER + bad * 3, max_parse_errors=2).importable is False


def test_cli_check_needs_no_database(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("DATAPULSE_IMPORTER_URL", raising=False)
    monkeypatch.delenv("DATAPULSE_REPORT_URL", raising=False)
    path = tmp_path / "ok.csv"
    path.write_text(HEADER + GOOD, encoding="utf-8")

    result = runner.invoke(app, ["check", str(path)])

    assert result.exit_code == 0, result.output
    assert "accepted   1" in result.stdout
    assert "importable: yes" in result.stdout


def test_cli_check_exits_nonzero_when_the_file_would_be_refused(tmp_path: Path) -> None:
    path = tmp_path / "broken.csv"
    path.write_text("not,the,expected,header\n1,2,3,4\n", encoding="utf-8")

    result = runner.invoke(app, ["check", str(path)])

    assert result.exit_code == 1
    assert "E_HEADER_MISSING_COLUMNS" in result.output


def test_cli_check_json(tmp_path: Path) -> None:
    path = tmp_path / "ok.csv"
    path.write_text(HEADER + GOOD, encoding="utf-8")

    result = runner.invoke(app, ["check", str(path), "--json"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["accepted"] == 1
    assert payload["net_revenue"] == "19.00"
    assert payload["clean"] is True
