"""Unit tests for header and row validation."""

from __future__ import annotations

from datetime import UTC
from decimal import Decimal

import pytest

from datapulse.reference import PRODUCT_IDS, STORE_IDS
from datapulse.validate import (
    HeaderError,
    parse_money,
    parse_timestamp,
    redact_summary,
    validate_header,
    validate_row,
)
from tests.helpers import row

STORES = set(STORE_IDS)
PRODUCTS = set(PRODUCT_IDS)


def validate(raw: dict[str, str]):
    return validate_row(raw, row_number=2, store_ids=STORES, product_ids=PRODUCTS)


def test_valid_row_is_normalized_to_utc() -> None:
    validated, errors = validate(row(sold_at="2026-03-01T01:30:00+02:00"))
    assert errors == []
    assert validated is not None
    assert validated.sold_at == validated.sold_at.astimezone(UTC)
    assert validated.sold_at.isoformat() == "2026-02-28T23:30:00+00:00"
    assert validated.unit_price == Decimal("10.00")
    assert validated.line_net == Decimal("10.00")


def test_line_net_uses_decimals_exactly() -> None:
    validated, errors = validate(row(quantity="3", unit_price="19.99", discount="0.01"))
    assert errors == []
    assert validated is not None
    assert validated.line_net == Decimal("59.96")


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        (row(transaction_id=""), "E_ID_EMPTY"),
        (row(line_id=""), "E_ID_EMPTY"),
        (row(transaction_id="T" * 81), "E_FIELD_TOO_LONG"),
        (row(store_id="S999"), "E_UNKNOWN_STORE"),
        (row(product_id="P999"), "E_UNKNOWN_PRODUCT"),
        (row(sold_at="2026-02-28 12:00"), "E_TIMESTAMP_NO_TZ"),
        (row(sold_at="not-a-date"), "E_TIMESTAMP_FORMAT"),
        (row(quantity="0"), "E_QUANTITY_INVALID"),
        (row(quantity="2.5"), "E_QUANTITY_INVALID"),
        (row(quantity="-2"), "E_QUANTITY_INVALID"),
        (row(unit_price="-5.00"), "E_MONEY_NEGATIVE"),
        (row(unit_price="12.345"), "E_MONEY_FORMAT"),
        (row(unit_price="abc"), "E_MONEY_FORMAT"),
        (row(discount=""), "E_MONEY_FORMAT"),
        (row(quantity="1", unit_price="10.00", discount="10.01"), "E_DISCOUNT_EXCEEDS_GROSS"),
    ],
)
def test_invalid_rows_report_the_expected_code(raw: dict[str, str], code: str) -> None:
    validated, errors = validate(raw)
    assert validated is None
    assert errors
    assert errors[0].code == code


def test_discount_equal_to_gross_is_allowed() -> None:
    validated, errors = validate(row(quantity="2", unit_price="10.00", discount="20.00"))
    assert errors == []
    assert validated is not None
    assert validated.line_net == Decimal("0.00")


def test_timestamp_accepts_z_suffix() -> None:
    parsed, error = parse_timestamp("2026-02-28T23:30:00Z")
    assert error is None
    assert parsed is not None
    assert parsed.isoformat() == "2026-02-28T23:30:00+00:00"


def test_money_rejects_three_decimals() -> None:
    assert parse_money("19.999", "unit_price")[1].code == "E_MONEY_FORMAT"
    assert parse_money("19.9", "unit_price")[0] == Decimal("19.90")


def test_payload_hash_is_timezone_independent() -> None:
    first, _ = validate(row(sold_at="2026-03-01T01:30:00+02:00"))
    second, _ = validate(row(sold_at="2026-02-28T23:30:00Z"))
    assert first is not None and second is not None
    assert first.payload_hash == second.payload_hash


def test_payload_hash_changes_with_business_values() -> None:
    base, _ = validate(row(quantity="2"))
    changed, _ = validate(row(quantity="3"))
    assert base is not None and changed is not None
    assert base.payload_hash != changed.payload_hash


def test_header_accepts_the_contract_columns() -> None:
    validate_header(
        ["transaction_id", "line_id", "store_id", "product_id", "sold_at", "quantity",
         "unit_price", "discount"]
    )


@pytest.mark.parametrize(
    ("columns", "code"),
    [
        ([], "E_HEADER_EMPTY"),
        (["transaction_id", "line_id"], "E_HEADER_MISSING_COLUMNS"),
        (
            ["transaction_id", "line_id", "store_id", "product_id", "sold_at", "quantity",
             "unit_price", "discount", "notes"],
            "E_HEADER_UNKNOWN_COLUMNS",
        ),
        (
            ["transaction_id", "line_id", "store_id", "product_id", "sold_at", "quantity",
             "unit_price", "discount", "discount"],
            "E_HEADER_DUPLICATE_COLUMN",
        ),
    ],
)
def test_malformed_headers_are_rejected(columns: list[str], code: str) -> None:
    with pytest.raises(HeaderError) as excinfo:
        validate_header(columns)
    assert excinfo.value.code == code


def test_rejection_summary_does_not_reproduce_the_payload() -> None:
    raw = row(transaction_id="CUSTOMER-SECRET-42", store_id="S999")
    _, errors = validate(raw)
    summary = redact_summary(raw, errors)
    rendered = repr(summary)
    assert "CUSTOMER-SECRET-42" not in rendered
    assert "S999" not in rendered
    assert "E_UNKNOWN_STORE" in summary["codes"]
