"""DP-A1 to DP-A4: counts, idempotency, conflicts, failure and retry."""

from __future__ import annotations

import random
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from datapulse.config import Settings
from datapulse.generate import FixtureSpec, generate_fixture
from datapulse.ingest import ImportFailure, import_file
from datapulse.validate import REQUIRED_COLUMNS
from tests.helpers import read_csv, row, write_csv


def build_fixture(tmp_path: Path, **overrides: object) -> tuple[Path, dict]:
    values = {
        "seed": 42,
        "lines": 100,
        "invalid": 5,
        "duplicates": 5,
        "days": 7,
        "out_csv": tmp_path / "sample.csv",
    }
    values.update(overrides)
    spec = FixtureSpec(**values)  # type: ignore[arg-type]
    manifest = generate_fixture(spec)
    return spec.out_csv, manifest


def scalar(engine: Engine, sql: str, **params: object) -> object:
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar()


def test_dp_a1_counts_match_the_manifest(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    csv_path, manifest = build_fixture(tmp_path)
    outcome = import_file(csv_path, settings, engine=importer_engine)

    expected = manifest["expected"]
    assert outcome.status == "COMPLETED"
    assert outcome.accepted == 100 == expected["accepted"]
    assert outcome.rejected == 5 == expected["rejected"]
    assert outcome.duplicate == 5 == expected["duplicate"]
    assert outcome.source_rows == 110
    assert outcome.run_id == 1

    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == 100
    assert scalar(importer_engine, "SELECT count(*) FROM rejections") == 5
    assert str(
        scalar(importer_engine, "SELECT sum(line_net) FROM sales_lines")
    ) == expected["net_revenue"]
    assert scalar(importer_engine, "SELECT count(*) FROM staging_sales") == 0

    with importer_engine.connect() as conn:
        run = conn.execute(
            text(
                "SELECT status, accepted_count, duplicate_count, rejected_count "
                "FROM import_runs WHERE id = 1"
            )
        ).one()
    assert tuple(run) == ("COMPLETED", 100, 5, 5)


def test_dp_a2_reimport_is_idempotent(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    csv_path, manifest = build_fixture(tmp_path)
    first = import_file(csv_path, settings, engine=importer_engine)
    revenue_before = scalar(importer_engine, "SELECT sum(line_net) FROM sales_lines")
    assert str(revenue_before) == manifest["expected"]["net_revenue"]

    # identical file -> skipped on the file hash
    again = import_file(csv_path, settings, engine=importer_engine)
    assert again.skipped is True
    assert again.status == "SKIPPED"
    assert again.accepted == 0

    # same rows, different order -> different hash, every row classified duplicate
    rows = read_csv(csv_path)
    random.Random(99).shuffle(rows)
    reordered = write_csv(tmp_path / "sample_reordered.csv", rows)
    third = import_file(reordered, settings, engine=importer_engine)
    assert third.status == "COMPLETED"
    assert third.accepted == 0
    # 100 unique lines + 5 exact copies are duplicates, 5 rows are still invalid
    assert third.duplicate == len(rows) - 5
    assert third.rejected == 5

    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == first.accepted
    assert scalar(importer_engine, "SELECT sum(line_net) FROM sales_lines") == revenue_before
    assert scalar(importer_engine, "SELECT count(*) FROM import_runs") == 3


def test_dp_a3_conflicting_duplicate_is_quarantined(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    csv_path, _ = build_fixture(tmp_path)
    import_file(csv_path, settings, engine=importer_engine)
    with importer_engine.connect() as conn:
        original = conn.execute(
            text(
                "SELECT transaction_id, line_id, quantity, unit_price, line_net "
                "FROM sales_lines ORDER BY id LIMIT 1"
            )
        ).one()
    revenue_before = scalar(importer_engine, "SELECT sum(line_net) FROM sales_lines")

    rows = read_csv(csv_path)
    target = next(
        item
        for item in rows
        if item["transaction_id"] == original.transaction_id
        and item["line_id"] == original.line_id
    )
    target["quantity"] = str(int(original.quantity) + 1)
    conflicting = write_csv(tmp_path / "sample_conflict.csv", rows)

    outcome = import_file(conflicting, settings, engine=importer_engine)
    assert outcome.accepted == 0
    # one conflicting line plus the five invalid rows are quarantined
    assert outcome.rejected == 6
    assert outcome.duplicate == len(rows) - 6

    with importer_engine.connect() as conn:
        unchanged = conn.execute(
            text(
                "SELECT quantity, unit_price, line_net FROM sales_lines "
                "WHERE transaction_id = :t AND line_id = :l"
            ),
            {"t": original.transaction_id, "l": original.line_id},
        ).one()
    assert unchanged.quantity == original.quantity
    assert unchanged.line_net == original.line_net
    assert scalar(importer_engine, "SELECT sum(line_net) FROM sales_lines") == revenue_before

    conflicts = scalar(
        importer_engine,
        "SELECT count(*) FROM rejections WHERE run_id = :rid "
        "AND error_code = 'E_CONFLICTING_DUPLICATE'",
        rid=outcome.run_id,
    )
    assert conflicts == 1


def test_intra_file_conflict_keeps_the_first_row(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    path = write_csv(
        tmp_path / "intra_conflict.csv",
        [
            row(transaction_id="T1", line_id="L1", quantity="2", unit_price="10.00"),
            row(transaction_id="T1", line_id="L1", quantity="5", unit_price="10.00"),
        ],
    )
    outcome = import_file(path, settings, engine=importer_engine)
    assert outcome.accepted == 1
    assert outcome.rejected == 1
    assert scalar(importer_engine, "SELECT quantity FROM sales_lines") == 2


def test_dp_a4_malformed_header_rolls_back_and_retry_succeeds(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    broken = write_csv(
        tmp_path / "broken.csv",
        [row()],
        columns=["transaction_id", "line_id", "store_id", "product_id", "sold_at", "quantity"],
    )
    with pytest.raises(ImportFailure) as excinfo:
        import_file(broken, settings, engine=importer_engine)
    assert excinfo.value.run_id == 1
    assert "E_HEADER_MISSING_COLUMNS" in str(excinfo.value)

    assert scalar(importer_engine, "SELECT status FROM import_runs WHERE id = 1") == "FAILED"
    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == 0

    good = write_csv(tmp_path / "good.csv", [row()])
    outcome = import_file(good, settings, engine=importer_engine)
    assert outcome.status == "COMPLETED"
    assert outcome.accepted == 1
    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == 1


def test_dp_a4_parse_error_is_fatal(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    path = tmp_path / "ragged.csv"
    path.write_text(
        ",".join(REQUIRED_COLUMNS)
        + "\nT1,L1,S001,P001,2026-02-28T12:00:00Z,1,10.00,0.00,UNEXPECTED\n",
        encoding="utf-8",
    )
    with pytest.raises(ImportFailure):
        import_file(path, settings, engine=importer_engine)
    assert scalar(importer_engine, "SELECT status FROM import_runs WHERE id = 1") == "FAILED"
    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == 0


def test_dp_a4_simulated_database_failure_rolls_back(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    csv_path, _ = build_fixture(tmp_path)
    failing = replace(settings, fault_inject="after_stage")

    with pytest.raises(ImportFailure) as excinfo:
        import_file(csv_path, failing, engine=importer_engine)
    assert excinfo.value.run_id == 1
    assert "injected fault" in str(excinfo.value)

    assert scalar(importer_engine, "SELECT status FROM import_runs WHERE id = 1") == "FAILED"
    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == 0
    assert scalar(importer_engine, "SELECT count(*) FROM staging_sales") == 0
    assert scalar(importer_engine, "SELECT count(*) FROM rejections") == 0

    retry = import_file(csv_path, settings, engine=importer_engine)
    assert retry.status == "COMPLETED"
    assert retry.accepted == 100
    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == 100


def test_dp_a4_fault_after_merge_rolls_back_inserted_rows(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    csv_path, _ = build_fixture(tmp_path)
    with pytest.raises(ImportFailure):
        import_file(
            csv_path, replace(settings, fault_inject="after_merge"), engine=importer_engine
        )
    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == 0
    assert scalar(importer_engine, "SELECT status FROM import_runs WHERE id = 1") == "FAILED"

    retry = import_file(csv_path, settings, engine=importer_engine)
    assert retry.accepted == 100


def test_row_cap_is_enforced(settings: Settings, importer_engine: Engine, tmp_path: Path) -> None:
    csv_path, _ = build_fixture(tmp_path)
    with pytest.raises(ImportFailure) as excinfo:
        import_file(csv_path, replace(settings, max_rows=50), engine=importer_engine)
    assert "row limit" in str(excinfo.value)
    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == 0


def test_parse_error_cap_is_enforced(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    csv_path, _ = build_fixture(tmp_path, lines=10, invalid=8, duplicates=0)
    with pytest.raises(ImportFailure) as excinfo:
        import_file(csv_path, replace(settings, max_parse_errors=3), engine=importer_engine)
    assert "parse-error cap" in str(excinfo.value)
    assert scalar(importer_engine, "SELECT count(*) FROM sales_lines") == 0


def test_oversized_file_is_rejected_before_reading(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    csv_path, _ = build_fixture(tmp_path, lines=20, invalid=0, duplicates=0)
    with pytest.raises(ImportFailure) as excinfo:
        import_file(csv_path, replace(settings, max_file_bytes=1024), engine=importer_engine)
    assert "limit is" in str(excinfo.value)
    assert scalar(importer_engine, "SELECT count(*) FROM import_runs") == 0


def test_rejections_store_redacted_fields(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    path = write_csv(
        tmp_path / "reject.csv",
        [row(transaction_id="CUSTOMER-SECRET-1", store_id="S999")],
    )
    import_file(path, settings, engine=importer_engine)
    summary = scalar(importer_engine, "SELECT field_summary FROM rejections")
    assert "CUSTOMER-SECRET-1" not in str(summary)
    assert summary["codes"] == ["E_UNKNOWN_STORE"]


def test_money_is_stored_as_exact_numeric(
    settings: Settings, importer_engine: Engine, tmp_path: Path
) -> None:
    path = write_csv(
        tmp_path / "money.csv",
        [row(quantity="3", unit_price="19.99", discount="0.01")],
    )
    import_file(path, settings, engine=importer_engine)
    with importer_engine.connect() as conn:
        stored = conn.execute(text("SELECT unit_price, discount, line_net FROM sales_lines")).one()
    assert stored.unit_price == Decimal("19.99")
    assert stored.discount == Decimal("0.01")
    assert stored.line_net == Decimal("59.96")
