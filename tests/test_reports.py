"""DP-A5: exact decimal totals, UTC date boundaries, read-only dashboard role."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import ProgrammingError

from datapulse import reports
from datapulse.config import Settings
from datapulse.generate import FixtureSpec, generate_fixture
from datapulse.ingest import import_file
from tests.helpers import row, write_csv


def decimal_rows(rows: list[dict[str, object]], key: str = "sales_date") -> dict[str, dict]:
    return {str(item[key]): item for item in rows}


def test_dp_a5_decimal_and_date_boundary_totals(
    settings: Settings, importer_engine: Engine, report_engine_fixture: Engine, tmp_path: Path
) -> None:
    path = write_csv(
        tmp_path / "boundary.csv",
        [
            # 2026-02-28 UTC
            row("T1", "L1", sold_at="2026-02-28T23:30:00+00:00", quantity="3",
                unit_price="19.99", discount="0.01"),
            row("T1", "L2", sold_at="2026-02-28T23:45:00+00:00", quantity="1",
                unit_price="0.10"),
            row("T2", "L1", sold_at="2026-02-28T23:50:00+00:00", quantity="1",
                unit_price="0.20"),
            # local time +02:00, but 2026-02-28 in UTC
            row("T4", "L1", sold_at="2026-03-01T00:30:00+02:00", quantity="1",
                unit_price="5.00"),
            row("T5", "L1", sold_at="2026-03-01T01:30:00+02:00", quantity="1",
                unit_price="7.00"),
            # 2026-03-01 UTC
            row("T3", "L1", sold_at="2026-03-01T00:30:00+00:00", quantity="1",
                unit_price="10.00"),
        ],
    )
    outcome = import_file(path, settings, engine=importer_engine)
    assert outcome.accepted == 6

    report = reports.build_report(
        report_engine_fixture,
        date(2026, 2, 26),
        date(2026, 3, 2),
    )
    daily = decimal_rows(report["daily"])

    assert set(daily) == {
        "2026-02-26",
        "2026-02-27",
        "2026-02-28",
        "2026-03-01",
        "2026-03-02",
    }
    assert Decimal(daily["2026-02-28"]["net_revenue"]) == Decimal("72.26")
    assert daily["2026-02-28"]["transaction_count"] == 4
    assert Decimal(daily["2026-03-01"]["net_revenue"]) == Decimal("10.00")
    assert daily["2026-03-01"]["transaction_count"] == 1
    # missing periods are reported as zero, not omitted
    assert Decimal(daily["2026-02-26"]["net_revenue"]) == Decimal("0.00")
    assert daily["2026-02-26"]["line_count"] == 0

    with importer_engine.connect() as conn:
        stored = conn.execute(text("SELECT sum(line_net) FROM sales_lines")).scalar()
    assert stored == Decimal("82.26")


def test_dp_a5_dashboard_role_cannot_write(report_engine_fixture: Engine) -> None:
    write_statements = [
        "INSERT INTO sales_lines (transaction_id, line_id, store_id, product_id, sold_at,"
        " quantity, unit_price, discount, payload_hash, run_id)"
        " VALUES ('X', 'Y', 1, 1, now(), 1, 1.00, 0.00, 'hash', 1)",
        "UPDATE stores SET name = 'hacked'",
        "DELETE FROM sales_lines",
        "TRUNCATE sales_lines",
        "CREATE TABLE sneak (id int)",
    ]
    for statement in write_statements:
        with (
            pytest.raises(ProgrammingError) as excinfo,
            report_engine_fixture.begin() as conn,
        ):
            conn.execute(text(statement))
        assert "permission denied" in str(excinfo.value).lower(), statement


def test_dp_a5_dashboard_role_can_read_views_and_functions(
    settings: Settings, importer_engine: Engine, report_engine_fixture: Engine, tmp_path: Path
) -> None:
    path = write_csv(tmp_path / "one.csv", [row(quantity="2", unit_price="5.00")])
    import_file(path, settings, engine=importer_engine)

    with report_engine_fixture.connect() as conn:
        revenue = conn.execute(text("SELECT net_revenue FROM v_daily_revenue")).scalar()
        totals = conn.execute(
            text("SELECT * FROM dp_report_totals(date '2026-02-01', date '2026-03-01')")
        ).all()
    assert revenue == Decimal("10.00")
    assert len(totals) == 29


def test_store_and_product_filters(
    settings: Settings, importer_engine: Engine, report_engine_fixture: Engine, tmp_path: Path
) -> None:
    path = write_csv(
        tmp_path / "stores.csv",
        [
            row("T1", "L1", store_id="S001", product_id="P001", quantity="1", unit_price="10.00"),
            row("T2", "L1", store_id="S002", product_id="P002", quantity="2", unit_price="10.00"),
            row("T3", "L1", store_id="S001", product_id="P001", quantity="1", unit_price="5.00"),
        ],
    )
    import_file(path, settings, engine=importer_engine)

    stores = reports.store_daily(
        report_engine_fixture, date(2026, 2, 28), date(2026, 2, 28), store="S001"
    )
    assert len(stores) == 1
    assert Decimal(stores[0]["net_revenue"]) == Decimal("15.00")
    assert stores[0]["store_external_id"] == "S001"

    top = reports.top_products(
        report_engine_fixture, date(2026, 2, 1), date(2026, 3, 1), store="S001", limit=1
    )
    assert len(top) == 1
    assert top[0]["product_id"] == "P001"
    assert Decimal(top[0]["net_revenue"]) == Decimal("15.00")

    everything = reports.top_products(
        report_engine_fixture, date(2026, 2, 1), date(2026, 3, 1), limit=5
    )
    assert [item["product_id"] for item in everything] == ["P002", "P001"]


def test_category_trends_are_zero_filled(
    settings: Settings, importer_engine: Engine, report_engine_fixture: Engine, tmp_path: Path
) -> None:
    path = write_csv(
        tmp_path / "cat.csv", [row(product_id="P001", quantity="1", unit_price="9.99")]
    )
    import_file(path, settings, engine=importer_engine)
    categories = reports.category_daily(
        report_engine_fixture, date(2026, 2, 28), date(2026, 2, 28)
    )
    by_category = {item["category"]: item for item in categories}
    assert Decimal(by_category["Electronics"]["net_revenue"]) == Decimal("9.99")
    assert Decimal(by_category["Grocery"]["net_revenue"]) == Decimal("0.00")


def test_quality_summary_reports_rejections(
    settings: Settings, importer_engine: Engine, report_engine_fixture: Engine, tmp_path: Path
) -> None:
    spec = FixtureSpec(seed=42, lines=20, invalid=4, duplicates=2, out_csv=tmp_path / "q.csv")
    generate_fixture(spec)
    import_file(spec.out_csv, settings, engine=importer_engine)

    quality = reports.quality(report_engine_fixture)
    assert quality["total_runs"] == 1
    assert quality["completed_runs"] == 1
    assert quality["total_accepted"] == 20
    assert quality["total_rejected"] == 4
    assert quality["last_successful_run_id"] == 1
    assert Decimal(str(quality["rejection_rate"])) > Decimal("0")

    codes = reports.rejection_codes(report_engine_fixture)
    assert sum(int(item["occurrences"]) for item in codes) == 4

    last = reports.last_successful_import(report_engine_fixture)
    assert last is not None
    assert last["run_id"] == 1
    assert last["accepted_count"] == 20


def test_csv_export_escapes_formula_cells(tmp_path: Path) -> None:
    assert reports.sanitize_cell("=1+1") == "'=1+1"
    assert reports.sanitize_cell("+SUM(A1)") == "'+SUM(A1)"
    assert reports.sanitize_cell("@cmd") == "'@cmd"
    assert reports.sanitize_cell("S001") == "S001"

    target = tmp_path / "export.csv"
    reports.write_csv(
        [{"store_external_id": "=cmd|'/c calc'!A1", "net_revenue": "10.00"}], target
    )
    assert target.read_text(encoding="utf-8").splitlines()[1].startswith("'=cmd")


def test_report_rejects_reversed_range(report_engine_fixture: Engine) -> None:
    with pytest.raises(ValueError):
        reports.build_report(
            report_engine_fixture, date(2026, 3, 2), date(2026, 3, 1)
        )
