"""Read-only reporting (DP-04).

Every query goes through a parameterized SQL function created by the second
migration, and the module is meant to run on the dashboard role, which holds
``SELECT`` on views and ``EXECUTE`` on those functions only.

Exports escape formula-leading cells so that a spreadsheet cannot execute
imported text (``=``, ``+``, ``-``, ``@``, tab, carriage return).
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, text

FORMULA_NOTE = (
    "line net = quantity x unit_price - discount (line level); "
    "revenue = sum(line net); transaction count = count(distinct transaction_id); "
    "dates are aggregated by UTC date. VAT, refunds and multi-currency are out of MVP scope."
)
EXPORT_UNSAFE_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula injection in exported text cells."""
    if isinstance(value, str) and value.startswith(EXPORT_UNSAFE_PREFIXES):
        return "'" + value
    return value


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def _rows(result: Any) -> list[dict[str, Any]]:
    return [{key: _jsonable(value) for key, value in row._mapping.items()} for row in result]


def daily_totals(engine: Engine, date_from: date, date_to: date) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return _rows(
            conn.execute(
                text("SELECT * FROM dp_report_totals(:p_from, :p_to)"),
                {"p_from": date_from, "p_to": date_to},
            )
        )


def store_daily(
    engine: Engine, date_from: date, date_to: date, store: str | None = None
) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return _rows(
            conn.execute(
                text("SELECT * FROM dp_report_stores(:p_from, :p_to, :p_store)"),
                {"p_from": date_from, "p_to": date_to, "p_store": store},
            )
        )


def category_daily(engine: Engine, date_from: date, date_to: date) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return _rows(
            conn.execute(
                text("SELECT * FROM dp_report_categories(:p_from, :p_to)"),
                {"p_from": date_from, "p_to": date_to},
            )
        )


def top_products(
    engine: Engine,
    date_from: date,
    date_to: date,
    store: str | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return _rows(
            conn.execute(
                text("SELECT * FROM dp_report_top_products(:p_from, :p_to, :p_store, :p_limit)"),
                {"p_from": date_from, "p_to": date_to, "p_store": store, "p_limit": limit},
            )
        )


def quality(engine: Engine) -> dict[str, Any]:
    with engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM dp_report_quality()")).one()
        return {key: _jsonable(value) for key, value in row._mapping.items()}


def rejection_codes(engine: Engine, run_id: int | None = None) -> list[dict[str, Any]]:
    with engine.connect() as conn:
        return _rows(
            conn.execute(
                text("SELECT * FROM dp_report_rejection_codes(:p_run_id)"), {"p_run_id": run_id}
            )
        )


def last_successful_import(engine: Engine) -> dict[str, Any] | None:
    with engine.connect() as conn:
        row = conn.execute(
            text(
                """
                SELECT run_id, finished_at, file_name,
                       accepted_count, duplicate_count, rejected_count
                FROM v_import_quality
                WHERE status = 'COMPLETED'
                ORDER BY finished_at DESC NULLS LAST, run_id DESC
                LIMIT 1
                """
            )
        ).first()
        if row is None:
            return None
        return {key: _jsonable(value) for key, value in row._mapping.items()}


def build_report(
    engine: Engine,
    date_from: date,
    date_to: date,
    *,
    store: str | None = None,
    top: int = 5,
) -> dict[str, Any]:
    """Bounded aggregate report for one date range (and optional store)."""
    if date_to < date_from:
        raise ValueError("date_to must not be before date_from")
    return {
        "range": {"from": date_from.isoformat(), "to": date_to.isoformat()},
        "store": store,
        "daily": daily_totals(engine, date_from, date_to),
        "stores": store_daily(engine, date_from, date_to, store),
        "categories": category_daily(engine, date_from, date_to),
        "top_products": top_products(engine, date_from, date_to, store, top),
        "quality": quality(engine),
        "rejections": rejection_codes(engine),
        "formula": FORMULA_NOTE,
        "timezone": "UTC",
    }


def write_csv(rows: Sequence[Mapping[str, Any]], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not rows:
        target.write_text("", encoding="utf-8")
        return target
    fieldnames = list(rows[0].keys())
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: sanitize_cell(row.get(key)) for key in fieldnames})
    return target


def export_daily_csv(rows: Iterable[Mapping[str, Any]], path: str | Path) -> Path:
    """Export the aggregated daily series (the primary aggregate result)."""
    return write_csv(list(rows), path)


def export_json(report: Mapping[str, Any], path: str | Path) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return target
