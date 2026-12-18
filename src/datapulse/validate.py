"""Row and header validation.

Rules implemented here come from the specification:

* ``transaction_id`` / ``line_id``: trimmed, non-empty, max 80 characters.
* ``store_id`` / ``product_id``: must exist in the seeded reference lists.
* ``sold_at``: ISO 8601 **with** timezone; normalized to UTC.
* ``quantity``: positive integer.
* ``unit_price`` / ``discount``: non-negative decimal, at most 2 decimals,
  ``discount <= quantity * unit_price``.

Validation never mutates stored data and never executes CSV content: every
field is parsed as text with explicit regular expressions or ``Decimal``.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

REQUIRED_COLUMNS: tuple[str, ...] = (
    "transaction_id",
    "line_id",
    "store_id",
    "product_id",
    "sold_at",
    "quantity",
    "unit_price",
    "discount",
)

MONEY_RE = re.compile(r"^\d{1,9}(\.\d{1,2})?$")
NEGATIVE_MONEY_RE = re.compile(r"^-\d{1,9}(\.\d{1,2})?$")
QUANTITY_RE = re.compile(r"^[1-9]\d{0,7}$")
CENT = Decimal("0.01")
ZERO = Decimal("0.00")


class HeaderError(ValueError):
    """Raised when the CSV header cannot be accepted for import."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class RowError:
    code: str
    field: str | None = None


@dataclass(frozen=True, slots=True)
class ValidatedRow:
    transaction_id: str
    line_id: str
    store_external_id: str
    product_external_id: str
    sold_at: datetime
    quantity: int
    unit_price: Decimal
    discount: Decimal
    payload_hash: str

    @property
    def line_net(self) -> Decimal:
        return (self.quantity * self.unit_price - self.discount).quantize(CENT)


def validate_header(columns: Sequence[str], *, max_column_length: int = 80) -> None:
    """Reject malformed, duplicated, unknown or missing header columns."""
    names = [str(column).strip() for column in columns]
    if not names:
        raise HeaderError("E_HEADER_EMPTY", "the file has no header row")
    if len(set(names)) != len(names):
        raise HeaderError("E_HEADER_DUPLICATE_COLUMN", "the header repeats a column name")
    too_long = [name for name in names if len(name) > max_column_length]
    if too_long:
        raise HeaderError(
            "E_HEADER_COLUMN_TOO_LONG",
            f"header column longer than {max_column_length} characters: {too_long[:3]}",
        )
    missing = [name for name in REQUIRED_COLUMNS if name not in names]
    if missing:
        raise HeaderError("E_HEADER_MISSING_COLUMNS", f"missing columns: {missing}")
    unknown = [name for name in names if name not in REQUIRED_COLUMNS]
    if unknown:
        raise HeaderError("E_HEADER_UNKNOWN_COLUMNS", f"unknown columns: {unknown}")


def parse_timestamp(value: str) -> tuple[datetime | None, RowError | None]:
    """Parse ISO 8601 and normalize to UTC. A missing timezone is an error."""
    text = value.strip()
    if not text:
        return None, RowError("E_TIMESTAMP_FORMAT", "sold_at")
    candidate = text
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        return None, RowError("E_TIMESTAMP_FORMAT", "sold_at")
    if parsed.tzinfo is None:
        return None, RowError("E_TIMESTAMP_NO_TZ", "sold_at")
    return parsed.astimezone(UTC), None


def parse_money(value: str, field: str) -> tuple[Decimal | None, RowError | None]:
    text = value.strip()
    if not text:
        return None, RowError("E_MONEY_FORMAT", field)
    if NEGATIVE_MONEY_RE.match(text):
        return None, RowError("E_MONEY_NEGATIVE", field)
    if not MONEY_RE.match(text):
        return None, RowError("E_MONEY_FORMAT", field)
    try:
        amount = Decimal(text)
    except InvalidOperation:  # pragma: no cover - guarded by the regex
        return None, RowError("E_MONEY_FORMAT", field)
    if amount.as_tuple().exponent < -2:
        return None, RowError("E_MONEY_FORMAT", field)
    return amount.quantize(CENT), None


def canonical_payload(
    *,
    store_external_id: str,
    product_external_id: str,
    sold_at: datetime,
    quantity: int,
    unit_price: Decimal,
    discount: Decimal,
) -> str:
    """Stable canonical JSON of the business payload (business key excluded)."""
    payload = {
        "discount": str(discount.quantize(CENT)),
        "product_id": product_external_id,
        "quantity": quantity,
        "sold_at": sold_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "store_id": store_external_id,
        "unit_price": str(unit_price.quantize(CENT)),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


def payload_hash(**kwargs: object) -> str:
    return hashlib.sha256(canonical_payload(**kwargs).encode("utf-8")).hexdigest()


def validate_row(
    raw: Mapping[str, str],
    *,
    row_number: int,
    store_ids: frozenset[str] | set[str],
    product_ids: frozenset[str] | set[str],
    max_column_length: int = 80,
) -> tuple[ValidatedRow | None, list[RowError]]:
    """Validate one CSV row.

    Returns ``(ValidatedRow, [])`` when the row is valid, otherwise
    ``(None, errors)`` with at least one error. Row numbers are 1-based file
    line numbers (the header is line 1).
    """
    del row_number  # kept in the signature so callers pass it explicitly
    errors: list[RowError] = []

    values = {column: str(raw.get(column, "")).strip() for column in REQUIRED_COLUMNS}

    too_long = [
        column for column, value in values.items() if len(value) > max_column_length
    ]
    for column in too_long:
        errors.append(RowError("E_FIELD_TOO_LONG", column))

    transaction_id = values["transaction_id"]
    line_id = values["line_id"]
    if not transaction_id:
        errors.append(RowError("E_ID_EMPTY", "transaction_id"))
    if not line_id:
        errors.append(RowError("E_ID_EMPTY", "line_id"))

    store_external_id = values["store_id"]
    if store_external_id not in store_ids:
        errors.append(RowError("E_UNKNOWN_STORE", "store_id"))

    product_external_id = values["product_id"]
    if product_external_id not in product_ids:
        errors.append(RowError("E_UNKNOWN_PRODUCT", "product_id"))

    sold_at, timestamp_error = parse_timestamp(values["sold_at"])
    if timestamp_error:
        errors.append(timestamp_error)

    quantity_text = values["quantity"]
    if not QUANTITY_RE.match(quantity_text):
        errors.append(RowError("E_QUANTITY_INVALID", "quantity"))
        quantity = 0
    else:
        quantity = int(quantity_text)

    unit_price, unit_price_error = parse_money(values["unit_price"], "unit_price")
    if unit_price_error:
        errors.append(unit_price_error)

    discount, discount_error = parse_money(values["discount"], "discount")
    if discount_error:
        errors.append(discount_error)

    if (
        not errors
        and quantity > 0
        and unit_price is not None
        and discount is not None
        and discount > quantity * unit_price
    ):
        errors.append(RowError("E_DISCOUNT_EXCEEDS_GROSS", "discount"))

    if errors or sold_at is None or unit_price is None or discount is None:
        return None, errors

    return (
        ValidatedRow(
            transaction_id=transaction_id,
            line_id=line_id,
            store_external_id=store_external_id,
            product_external_id=product_external_id,
            sold_at=sold_at,
            quantity=quantity,
            unit_price=unit_price,
            discount=discount,
            payload_hash=payload_hash(
                store_external_id=store_external_id,
                product_external_id=product_external_id,
                sold_at=sold_at,
                quantity=quantity,
                unit_price=unit_price,
                discount=discount,
            ),
        ),
        [],
    )


def _mask(value: str) -> dict[str, object]:
    """Redacted view of a rejected value: length and a one-character stub.

    Rejected rows are kept for operations, not for analysis, so the stored
    summary must not reproduce the customer payload.
    """
    text = value.strip()
    return {"len": len(text), "stub": (text[:1] + "*" * (len(text) - 1))[:8] if text else ""}


def redact_summary(raw: Mapping[str, str], errors: Sequence[RowError]) -> dict[str, object]:
    fields: dict[str, object] = {}
    for error in errors:
        if error.field and error.field not in fields:
            fields[error.field] = _mask(str(raw.get(error.field, "")))
    return {
        "codes": sorted({error.code for error in errors}),
        "fields": fields,
    }
