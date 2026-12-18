"""Shared helpers for the test suite."""

from __future__ import annotations

import csv
from collections.abc import Iterable, Mapping
from pathlib import Path

from datapulse.validate import REQUIRED_COLUMNS


def write_csv(
    path: Path,
    rows: Iterable[Mapping[str, str]],
    columns: Iterable[str] = REQUIRED_COLUMNS,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(columns)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in fieldnames})
    return path


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def row(
    transaction_id: str = "T1",
    line_id: str = "L1",
    store_id: str = "S001",
    product_id: str = "P001",
    sold_at: str = "2026-02-28T12:00:00+00:00",
    quantity: str = "1",
    unit_price: str = "10.00",
    discount: str = "0.00",
) -> dict[str, str]:
    return {
        "transaction_id": transaction_id,
        "line_id": line_id,
        "store_id": store_id,
        "product_id": product_id,
        "sold_at": sold_at,
        "quantity": quantity,
        "unit_price": unit_price,
        "discount": discount,
    }
