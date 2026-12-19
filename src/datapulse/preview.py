"""Database-free dry run: what would an import do with this file?

``datapulse check FILE`` uses this module, and so does the "try it" box on the
project page, which runs it in the browser through Pyodide. Both therefore
exercise the *same* code that the importer uses: the CSV framing rules, the
header contract, :func:`datapulse.validate.validate_row` and the within-file
duplicate classification.

What it cannot see is the database, so it reports what a first import of the
file would do. Rows whose business key already exists in ``sales_lines`` are
classified by the importer, not here.

Nothing in this module imports pandas, SQLAlchemy or psycopg, so it stays
importable in a browser sandbox with no database.
"""

from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from datapulse import reference
from datapulse.validate import (
    CENT,
    REQUIRED_COLUMNS,
    ZERO,
    HeaderError,
    ValidatedRow,
    validate_header,
    validate_row,
)

DEFAULT_TOP = 5
EXAMPLE_ROWS = 8


@dataclass(frozen=True, slots=True)
class PreviewRejection:
    """One row the import would quarantine."""

    row_number: int
    code: str
    field: str | None = None


@dataclass(slots=True)
class PreviewResult:
    """Outcome of a dry run. ``importable`` is false when the file fails outright."""

    importable: bool = True
    fatal: str | None = None
    source_rows: int = 0
    accepted: int = 0
    duplicate: int = 0
    conflict: int = 0
    rejected: int = 0
    net_revenue: Decimal = ZERO
    transaction_count: int = 0
    daily: list[dict[str, Any]] = field(default_factory=list)
    top_products: list[dict[str, Any]] = field(default_factory=list)
    rejection_counts: list[dict[str, Any]] = field(default_factory=list)
    rejections: list[PreviewRejection] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return self.importable and not (self.rejected or self.conflict)

    def as_dict(self, *, example_rows: int = EXAMPLE_ROWS) -> dict[str, Any]:
        return {
            "importable": self.importable,
            "fatal": self.fatal,
            "clean": self.clean,
            "source_rows": self.source_rows,
            "accepted": self.accepted,
            "duplicate": self.duplicate,
            "conflict": self.conflict,
            "rejected": self.rejected,
            "net_revenue": str(self.net_revenue),
            "transaction_count": self.transaction_count,
            "daily": self.daily,
            "top_products": self.top_products,
            "rejection_counts": self.rejection_counts,
            "rejections": [
                {"row_number": row.row_number, "code": row.code, "field": row.field}
                for row in self.rejections[:example_rows]
            ],
        }


def _fatal(message: str, *, source_rows: int = 0) -> PreviewResult:
    return PreviewResult(importable=False, fatal=message, source_rows=source_rows)


def _daily_totals(rows: list[ValidatedRow]) -> list[dict[str, Any]]:
    """Per-UTC-date totals, zero-filled across the accepted range."""
    revenue: dict[date, Decimal] = defaultdict(lambda: ZERO)
    lines: Counter[date] = Counter()
    transactions: dict[date, set[str]] = defaultdict(set)
    for row in rows:
        day = row.sold_at.date()
        revenue[day] += row.line_net
        lines[day] += 1
        transactions[day].add(row.transaction_id)
    if not revenue:
        return []
    first, last = min(revenue), max(revenue)
    out: list[dict[str, Any]] = []
    day = first
    while day <= last:
        out.append(
            {
                "sales_date": day.isoformat(),
                "net_revenue": str(revenue[day].quantize(CENT)),
                "transaction_count": len(transactions[day]),
                "line_count": lines[day],
            }
        )
        day += timedelta(days=1)
    return out


def _top_products(rows: list[ValidatedRow], top: int) -> list[dict[str, Any]]:
    revenue: dict[str, Decimal] = defaultdict(lambda: ZERO)
    quantity: Counter[str] = Counter()
    for row in rows:
        revenue[row.product_external_id] += row.line_net
        quantity[row.product_external_id] += row.quantity
    ordered = sorted(revenue, key=lambda pid: (-revenue[pid], pid))[:top]
    return [
        {
            "product_id": pid,
            "name": reference.PRODUCT_NAME.get(pid, pid),
            "category": reference.PRODUCT_CATEGORY.get(pid, "-"),
            "net_revenue": str(revenue[pid].quantize(CENT)),
            "quantity": quantity[pid],
        }
        for pid in ordered
    ]


def _classify_within_file(
    staged: list[ValidatedRow],
) -> tuple[list[ValidatedRow], int, int]:
    """Split staged rows into (accepted, duplicate count, conflict count).

    Mirrors the ``classify_within_file`` statement in the importer: within one
    business key the first row wins; later rows are duplicates when they carry
    the same payload and conflicts when they carry a different one.
    """
    seen: dict[tuple[str, str], ValidatedRow] = {}
    accepted: list[ValidatedRow] = []
    duplicate = 0
    conflict = 0
    for row in staged:
        key = (row.transaction_id, row.line_id)
        first = seen.get(key)
        if first is None:
            seen[key] = row
            accepted.append(row)
        elif first.payload_hash == row.payload_hash:
            duplicate += 1
        else:
            conflict += 1
    return accepted, duplicate, conflict


def preview_csv(
    text: str,
    *,
    store_ids: frozenset[str] | set[str] | None = None,
    product_ids: frozenset[str] | set[str] | None = None,
    max_column_length: int = 80,
    max_rows: int = 500_000,
    max_parse_errors: int = 1_000,
    top: int = DEFAULT_TOP,
) -> PreviewResult:
    """Validate a CSV held in memory and predict the outcome of importing it.

    The framing rules are the importer's: the header must match exactly, every
    record must have the expected number of fields, and the row and parse-error
    caps fail the file instead of truncating it silently.
    """
    store_ids = reference.STORE_IDS if store_ids is None else store_ids
    product_ids = reference.PRODUCT_IDS if product_ids is None else product_ids

    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader)
    except StopIteration:
        return _fatal("malformed CSV: the file is empty")
    except csv.Error as exc:
        return _fatal(f"malformed CSV: {exc}")

    try:
        validate_header(header, max_column_length=max_column_length)
    except HeaderError as exc:
        return _fatal(f"{exc.code}: {exc}")

    expected_fields = len(REQUIRED_COLUMNS)
    staged: list[ValidatedRow] = []
    rejections: list[PreviewRejection] = []
    source_rows = 0

    try:
        for fields in reader:
            if len(fields) != expected_fields:
                return _fatal(
                    f"malformed CSV: record {reader.line_num} has {len(fields)} fields, "
                    f"expected {expected_fields}",
                    source_rows=source_rows,
                )
            source_rows += 1
            if source_rows > max_rows:
                return _fatal(
                    f"file exceeds the row limit of {max_rows} rows", source_rows=source_rows
                )
            record = dict(zip(REQUIRED_COLUMNS, fields, strict=True))
            validated, errors = validate_row(
                record,
                row_number=source_rows + 1,  # the header is line 1
                store_ids=store_ids,
                product_ids=product_ids,
                max_column_length=max_column_length,
            )
            if validated is None:
                rejections.append(
                    PreviewRejection(
                        row_number=source_rows + 1,
                        code=errors[0].code,
                        field=errors[0].field,
                    )
                )
                if len(rejections) > max_parse_errors:
                    return _fatal(
                        f"rejected rows exceeded the parse-error cap of {max_parse_errors}",
                        source_rows=source_rows,
                    )
                continue
            staged.append(validated)
    except csv.Error as exc:
        return _fatal(f"malformed CSV: {exc}", source_rows=source_rows)

    accepted_rows, duplicate, conflict = _classify_within_file(staged)
    codes = Counter(row.code for row in rejections)
    return PreviewResult(
        importable=True,
        source_rows=source_rows,
        accepted=len(accepted_rows),
        duplicate=duplicate,
        conflict=conflict,
        rejected=len(rejections),
        net_revenue=sum((row.line_net for row in accepted_rows), ZERO).quantize(CENT),
        transaction_count=len({row.transaction_id for row in accepted_rows}),
        daily=_daily_totals(accepted_rows),
        top_products=_top_products(accepted_rows, top),
        rejection_counts=[
            {"code": code, "occurrences": count}
            for code, count in sorted(codes.items(), key=lambda item: (-item[1], item[0]))
        ],
        rejections=rejections,
    )
