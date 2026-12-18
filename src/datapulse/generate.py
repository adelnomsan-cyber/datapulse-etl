"""Deterministic fixture generation (DP-01).

``datapulse generate --seed 42`` writes a CSV plus an *expected totals
manifest*. The manifest is computed by running the same validation the
importer uses, so the acceptance tests compare database results against an
independently produced expectation instead of against the importer's own
output.

Determinism: all randomness comes from :class:`random.Random` seeded with the
``seed`` value, and the manifest contains no timestamps, so two runs with the
same arguments produce byte-identical files.
"""

from __future__ import annotations

import csv
import hashlib
import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

from datapulse import reference
from datapulse.validate import CENT, REQUIRED_COLUMNS, ZERO, ValidatedRow, validate_row

LOCAL_TZ = timezone(timedelta(hours=2))  # fixture timestamps are written with +02:00
DEFAULT_START_DATE = date(2026, 1, 5)

INVALID_TEMPLATES: tuple[tuple[str, dict[str, str]], ...] = (
    ("E_UNKNOWN_STORE", {"store_id": "S999"}),
    ("E_QUANTITY_INVALID", {"quantity": "0"}),
    ("E_TIMESTAMP_NO_TZ", {"sold_at": "2026-01-06 14:00"}),
    ("E_MONEY_NEGATIVE", {"unit_price": "-5.00"}),
    ("E_DISCOUNT_EXCEEDS_GROSS", {"quantity": "1", "unit_price": "10.00", "discount": "999.00"}),
    ("E_MONEY_FORMAT", {"unit_price": "12.345"}),
    ("E_ID_EMPTY", {"transaction_id": ""}),
    ("E_TIMESTAMP_FORMAT", {"sold_at": "not-a-date"}),
)


@dataclass(frozen=True, slots=True)
class FixtureSpec:
    seed: int = 42
    lines: int = 200
    invalid: int = 5
    duplicates: int = 5
    days: int = 7
    start_date: date = DEFAULT_START_DATE
    out_csv: Path = Path("fixtures/sample_sales.csv")
    out_manifest: Path | None = None

    def manifest_path(self) -> Path:
        if self.out_manifest is not None:
            return self.out_manifest
        return self.out_csv.with_suffix(".manifest.json")


def _valid_rows(spec: FixtureSpec) -> list[dict[str, str]]:
    rnd = random.Random(spec.seed)
    rows: list[dict[str, str]] = []
    transaction_index = 0
    while len(rows) < spec.lines:
        transaction_index += 1
        lines_per_transaction = rnd.choice([1, 1, 2, 2, 3])
        transaction_id = f"TX{spec.seed:03d}-{transaction_index:05d}"
        for line_number in range(1, lines_per_transaction + 1):
            if len(rows) >= spec.lines:
                break
            store_id = rnd.choice(reference.STORES)[0]
            product_id = rnd.choice(reference.PRODUCTS)[0]
            quantity = rnd.randint(1, 4)
            unit_price = (Decimal(rnd.randint(199, 129_999)) / 100).quantize(CENT)
            gross = (unit_price * quantity).quantize(CENT)
            if rnd.random() < 0.4:
                rate = Decimal(rnd.choice(["0.05", "0.10", "0.15"]))
                discount = (gross * rate).quantize(CENT, rounding=ROUND_HALF_UP)
            else:
                discount = ZERO
            day_offset = rnd.randrange(spec.days)
            sold_at = datetime.combine(
                spec.start_date + timedelta(days=day_offset),
                time(rnd.randint(8, 21), rnd.randint(0, 59), rnd.choice([0, 0, 0, 15, 30, 45])),
                tzinfo=LOCAL_TZ,
            )
            rows.append(
                {
                    "transaction_id": transaction_id,
                    "line_id": f"L{line_number:02d}",
                    "store_id": store_id,
                    "product_id": product_id,
                    "sold_at": sold_at.isoformat(),
                    "quantity": str(quantity),
                    "unit_price": f"{unit_price:.2f}",
                    "discount": f"{discount:.2f}",
                }
            )
    return rows


def _invalid_rows(spec: FixtureSpec, valid_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for index in range(spec.invalid):
        code, override = INVALID_TEMPLATES[index % len(INVALID_TEMPLATES)]
        base = dict(valid_rows[index % len(valid_rows)])
        base.update(
            {
                "transaction_id": f"BAD{spec.seed:03d}-{index + 1:03d}",
                "line_id": "L01",
            }
        )
        base.update(override)
        _, errors = validate_row(
            base,
            row_number=0,
            store_ids=reference.STORE_IDS,
            product_ids=reference.PRODUCT_IDS,
        )
        if not errors:
            raise RuntimeError(f"invalid template {code} unexpectedly validated")
        if errors[0].code != code:
            raise RuntimeError(f"invalid template {code} produced {errors[0].code}")
        rows.append(base)
    return rows


def _duplicate_rows(spec: FixtureSpec, valid_rows: list[dict[str, str]]) -> list[dict[str, str]]:
    if spec.duplicates <= 0:
        return []
    picker = random.Random(spec.seed + 7)
    chosen = picker.sample(range(len(valid_rows)), min(spec.duplicates, len(valid_rows)))
    return [dict(valid_rows[index]) for index in chosen]


def build_rows(spec: FixtureSpec) -> list[dict[str, str]]:
    """All fixture rows, shuffled deterministically so bad rows are interleaved."""
    valid = _valid_rows(spec)
    rows = [*valid, *_invalid_rows(spec, valid), *_duplicate_rows(spec, valid)]
    random.Random(spec.seed + 1).shuffle(rows)
    return rows


def _money(value: Decimal) -> str:
    return str(value.quantize(CENT))


def summarize(rows: list[dict[str, str]], spec: FixtureSpec) -> dict[str, Any]:
    """Expected import outcome for a fixture, computed independently of the loader."""
    accepted: dict[tuple[str, str], ValidatedRow] = {}
    rejected_codes: Counter[str] = Counter()
    for row in rows:
        validated, errors = validate_row(
            row,
            row_number=0,
            store_ids=reference.STORE_IDS,
            product_ids=reference.PRODUCT_IDS,
        )
        if validated is None:
            rejected_codes[errors[0].code] += 1
            continue
        accepted.setdefault((validated.transaction_id, validated.line_id), validated)

    by_date: defaultdict[str, Decimal] = defaultdict(lambda: ZERO)
    by_store: defaultdict[str, Decimal] = defaultdict(lambda: ZERO)
    by_category: defaultdict[str, Decimal] = defaultdict(lambda: ZERO)
    by_product: defaultdict[str, Decimal] = defaultdict(lambda: ZERO)
    product_quantity: Counter[str] = Counter()
    for line in accepted.values():
        by_date[line.sold_at.date().isoformat()] += line.line_net
        by_store[line.store_external_id] += line.line_net
        by_category[reference.PRODUCT_CATEGORY[line.product_external_id]] += line.line_net
        by_product[line.product_external_id] += line.line_net
        product_quantity[line.product_external_id] += line.quantity

    top_products = sorted(
        (
            {
                "product_id": product_id,
                "name": reference.PRODUCT_NAME[product_id],
                "net_revenue": _money(revenue),
                "quantity": product_quantity[product_id],
            }
            for product_id, revenue in by_product.items()
        ),
        key=lambda item: (-Decimal(item["net_revenue"]), item["product_id"]),
    )[:5]

    total_net = sum(by_date.values(), ZERO)
    rejected = sum(rejected_codes.values())
    return {
        "seed": spec.seed,
        "file": spec.out_csv.name,
        "rows": {
            "total": len(rows),
            "valid": len(accepted),
            "invalid": spec.invalid,
            "duplicate": len(rows) - len(accepted) - rejected,
        },
        "expected": {
            "accepted": len(accepted),
            "duplicate": len(rows) - len(accepted) - rejected,
            "rejected": rejected,
            "line_count": len(accepted),
            "transaction_count": len({line.transaction_id for line in accepted.values()}),
            "net_revenue": _money(total_net),
            "by_utc_date": {day: _money(value) for day, value in sorted(by_date.items())},
            "by_store": {store: _money(value) for store, value in sorted(by_store.items())},
            "by_category": {cat: _money(value) for cat, value in sorted(by_category.items())},
            "top_products": top_products,
            "rejected_codes": dict(sorted(rejected_codes.items())),
        },
        "aggregation": {
            "timezone": "UTC",
            "formula": "line_net = quantity * unit_price - discount; revenue = sum(line_net)",
            "transaction_count": "distinct transaction_id",
        },
    }


def write_csv(rows: list[dict[str, str]], path: Path) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REQUIRED_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def generate_fixture(spec: FixtureSpec) -> dict[str, Any]:
    """Write the fixture CSV and its manifest; return the manifest."""
    rows = build_rows(spec)
    digest = write_csv(rows, spec.out_csv)
    manifest = summarize(rows, spec)
    manifest["file_sha256"] = digest
    manifest_path = spec.manifest_path()
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest
