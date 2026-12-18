"""DP-01: deterministic fixture generation with expected totals."""

from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

from datapulse.generate import FixtureSpec, generate_fixture
from datapulse.reference import PRODUCT_CATEGORY, STORE_IDS
from datapulse.validate import validate_row
from tests.helpers import read_csv


def spec(tmp_path: Path, **overrides: object) -> FixtureSpec:
    values = {
        "seed": 42,
        "lines": 100,
        "invalid": 5,
        "duplicates": 5,
        "days": 7,
        "out_csv": tmp_path / "sample.csv",
    }
    values.update(overrides)
    return FixtureSpec(**values)  # type: ignore[arg-type]


def test_generation_is_byte_identical_for_the_same_seed(tmp_path: Path) -> None:
    first = generate_fixture(spec(tmp_path / "a"))
    second = generate_fixture(spec(tmp_path / "b"))
    assert first["file_sha256"] == second["file_sha256"]
    assert (tmp_path / "a" / "sample.csv").read_bytes() == (
        tmp_path / "b" / "sample.csv"
    ).read_bytes()
    first_manifest = (tmp_path / "a" / "sample.manifest.json").read_text()
    second_manifest = (tmp_path / "b" / "sample.manifest.json").read_text()
    assert first_manifest == second_manifest


def test_different_seed_produces_different_data(tmp_path: Path) -> None:
    first = generate_fixture(spec(tmp_path / "a", seed=42))
    second = generate_fixture(spec(tmp_path / "b", seed=7))
    assert first["file_sha256"] != second["file_sha256"]


def test_manifest_counts_match_the_spec(tmp_path: Path) -> None:
    manifest = generate_fixture(spec(tmp_path))
    assert manifest["rows"] == {"total": 110, "valid": 100, "invalid": 5, "duplicate": 5}
    assert manifest["expected"]["accepted"] == 100
    assert manifest["expected"]["duplicate"] == 5
    assert manifest["expected"]["rejected"] == 5


def test_manifest_totals_are_recomputable_from_the_csv(tmp_path: Path) -> None:
    manifest = generate_fixture(spec(tmp_path))
    rows = read_csv(tmp_path / "sample.csv")

    accepted: dict[tuple[str, str], Decimal] = {}
    rejected = 0
    for raw in rows:
        validated, errors = validate_row(
            raw, row_number=0, store_ids=set(STORE_IDS), product_ids=set(PRODUCT_CATEGORY)
        )
        if validated is None:
            rejected += 1
            continue
        accepted.setdefault((validated.transaction_id, validated.line_id), validated.line_net)

    total = sum(accepted.values(), Decimal("0.00"))
    assert len(accepted) == manifest["expected"]["accepted"]
    assert rejected == manifest["expected"]["rejected"]
    assert str(total.quantize(Decimal("0.01"))) == manifest["expected"]["net_revenue"]
    assert len({key[0] for key in accepted}) == manifest["expected"]["transaction_count"]


def test_manifest_records_aggregation_definitions(tmp_path: Path) -> None:
    manifest = generate_fixture(spec(tmp_path))
    assert manifest["aggregation"]["timezone"] == "UTC"
    assert "line_net" in manifest["aggregation"]["formula"]
    assert manifest["file_sha256"] == json.loads(
        (tmp_path / "sample.manifest.json").read_text()
    )["file_sha256"]


def test_top_products_are_sorted_by_revenue(tmp_path: Path) -> None:
    manifest = generate_fixture(spec(tmp_path))
    revenues = [Decimal(item["net_revenue"]) for item in manifest["expected"]["top_products"]]
    assert revenues == sorted(revenues, reverse=True)
    assert len(revenues) <= 5
