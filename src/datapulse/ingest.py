"""CSV import pipeline (DP-02, DP-03, DP-A1..DP-A4).

Sequence::

    CSV -> validate/normalize -> stage -> classify duplicates -> atomic merge

Properties that the acceptance tests rely on:

* The run row is committed **before** any data is touched, so a failed import
  leaves a visible ``FAILED`` run instead of silence.
* Data changes happen in exactly one transaction together with the run totals.
  Any exception rolls the whole load back, staging included.
* A session-level advisory lock serializes imports; a second concurrent import
  is refused instead of interleaving.
* An identical file (same SHA-256) that already completed is skipped.
* ``ON CONFLICT (transaction_id, line_id)`` is the final guard, so concurrent
  writers can never create duplicate business keys.
"""

from __future__ import annotations

import csv
import hashlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import Engine, delete, insert, select, text, update

from datapulse.config import Settings
from datapulse.db import importer_engine
from datapulse.models import (
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_RUNNING,
    STATUS_SKIPPED,
    ImportRun,
    Rejection,
    StagingSale,
)
from datapulse.validate import (
    REQUIRED_COLUMNS,
    HeaderError,
    redact_summary,
    validate_header,
    validate_row,
)

ADVISORY_LOCK_KEY = 6_512_776_391  # arbitrary int64, "datapulse:import"
FAULT_POINTS = ("after_stage", "after_merge")
FaultHook = Callable[[str], None]


class ImportFailure(RuntimeError):
    """Fatal import error. ``run_id`` is ``None`` when no run row was created."""

    def __init__(self, message: str, *, run_id: int | None = None) -> None:
        super().__init__(message)
        self.run_id = run_id


@dataclass(slots=True)
class ImportOutcome:
    run_id: int
    status: str
    accepted: int = 0
    duplicate: int = 0
    rejected: int = 0
    source_rows: int = 0
    skipped: bool = False
    error_message: str | None = None

    @property
    def ok(self) -> bool:
        return self.status in (STATUS_COMPLETED, STATUS_SKIPPED)

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "accepted": self.accepted,
            "duplicate": self.duplicate,
            "rejected": self.rejected,
            "source_rows": self.source_rows,
            "skipped": self.skipped,
            "error_message": self.error_message,
        }


def utcnow() -> datetime:
    return datetime.now(UTC)


def file_digest(path: Path, max_bytes: int) -> tuple[str, int]:
    size = path.stat().st_size
    if size > max_bytes:
        raise ImportFailure(f"file is {size} bytes, limit is {max_bytes} bytes")
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest(), size


def _hook_from_env(value: str | None) -> FaultHook | None:
    """Test-only seam: raise at a named point to prove rollback behaviour."""
    if not value:
        return None
    if value not in FAULT_POINTS:
        raise ImportFailure(f"unknown fault injection point {value!r}; use one of {FAULT_POINTS}")

    def hook(point: str) -> None:
        if point == value:
            raise RuntimeError(f"injected fault at {point}")

    return hook


def _reference_sets(engine: Engine) -> tuple[set[str], set[str]]:
    with engine.connect() as conn:
        store_ids = {row[0] for row in conn.execute(text("SELECT external_id FROM stores"))}
        product_ids = {row[0] for row in conn.execute(text("SELECT external_id FROM products"))}
    return store_ids, product_ids


def _read_chunks(path: Path, chunk_size: int, max_column_length: int) -> Iterator[pd.DataFrame]:
    """Stream the CSV in bounded chunks with a strict field-count check.

    The standard library reader is used for the framing so that a row with the
    wrong number of fields is a hard error: pandas would silently drop or shift
    the extra value, which is exactly the kind of quiet corruption this
    pipeline exists to prevent. Each chunk is handed on as a ``DataFrame``.
    """
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle)
        try:
            header = next(reader)
        except StopIteration as exc:
            raise ImportFailure("malformed CSV: the file is empty") from exc
        except csv.Error as exc:
            raise ImportFailure(f"malformed CSV: {exc}") from exc
        try:
            validate_header(header, max_column_length=max_column_length)
        except HeaderError as exc:
            raise ImportFailure(f"{exc.code}: {exc}") from exc

        expected_fields = len(REQUIRED_COLUMNS)
        buffer: list[list[str]] = []
        for fields in reader:
            if len(fields) != expected_fields:
                raise ImportFailure(
                    f"malformed CSV: record {reader.line_num} has {len(fields)} fields, "
                    f"expected {expected_fields}"
                )
            buffer.append(fields)
            if len(buffer) >= chunk_size:
                yield pd.DataFrame(buffer, columns=list(REQUIRED_COLUMNS))
                buffer = []
        if buffer:
            yield pd.DataFrame(buffer, columns=list(REQUIRED_COLUMNS))


MERGE_STATEMENTS = {
    "classify_existing": text(
        """
        UPDATE staging_sales AS s
        SET resolution = CASE WHEN e.payload_hash = s.payload_hash
                              THEN 'duplicate' ELSE 'conflict' END
        FROM sales_lines AS e
        WHERE s.run_id = :rid
          AND e.transaction_id = s.transaction_id
          AND e.line_id = s.line_id
          AND s.resolution IS NULL
        """
    ),
    "classify_within_file": text(
        """
        WITH groups AS (
            SELECT transaction_id, line_id, min(id) AS keep_id,
                   count(DISTINCT payload_hash) AS distinct_payloads
            FROM staging_sales
            WHERE run_id = :rid AND resolution IS NULL
            GROUP BY transaction_id, line_id
            HAVING count(*) > 1
        )
        UPDATE staging_sales AS s
        SET resolution = CASE WHEN g.distinct_payloads > 1 THEN 'conflict' ELSE 'duplicate' END
        FROM groups AS g
        WHERE s.run_id = :rid
          AND s.transaction_id = g.transaction_id
          AND s.line_id = g.line_id
          AND s.id <> g.keep_id
        """
    ),
    "record_conflicts": text(
        """
        INSERT INTO rejections (run_id, row_number, error_code, field_summary)
        SELECT s.run_id, s.row_number, 'E_CONFLICTING_DUPLICATE',
               jsonb_build_object(
                   'codes', jsonb_build_array('E_CONFLICTING_DUPLICATE'),
                   'fields', jsonb_build_object(
                       'transaction_id', jsonb_build_object('len', char_length(s.transaction_id)),
                       'line_id', jsonb_build_object('len', char_length(s.line_id))
                   )
               )
        FROM staging_sales AS s
        WHERE s.run_id = :rid AND s.resolution = 'conflict'
        """
    ),
    "count_staged": text(
        """
        SELECT count(*) FILTER (WHERE resolution = 'duplicate') AS duplicates,
               count(*) FILTER (WHERE resolution = 'conflict') AS conflicts,
               count(*) FILTER (WHERE resolution IS NULL) AS pending
        FROM staging_sales
        WHERE run_id = :rid
        """
    ),
    "merge": text(
        """
        INSERT INTO sales_lines (transaction_id, line_id, store_id, product_id, sold_at,
                                 quantity, unit_price, discount, payload_hash, run_id)
        SELECT s.transaction_id, s.line_id, st.id, p.id, s.sold_at,
               s.quantity, s.unit_price, s.discount, s.payload_hash, s.run_id
        FROM staging_sales AS s
        JOIN stores AS st ON st.external_id = s.store_external_id
        JOIN products AS p ON p.external_id = s.product_external_id
        WHERE s.run_id = :rid AND s.resolution IS NULL
        ON CONFLICT ON CONSTRAINT uq_sales_lines_business_key DO NOTHING
        RETURNING 1
        """
    ),
}


def _load(
    engine: Engine,
    run_id: int,
    path: Path,
    settings: Settings,
    hook: FaultHook | None,
) -> ImportOutcome:
    store_ids, product_ids = _reference_sets(engine)
    rejected = 0
    source_rows = 0

    with engine.begin() as conn:  # single data transaction
        conn.execute(delete(StagingSale).where(StagingSale.run_id == run_id))
        for chunk in _read_chunks(path, settings.chunk_size, settings.max_column_length):
            staged: list[dict[str, Any]] = []
            for record in chunk.to_dict("records"):
                source_rows += 1
                if source_rows > settings.max_rows:
                    raise ImportFailure(
                        f"file exceeds the row limit of {settings.max_rows} rows", run_id=run_id
                    )
                row_number = source_rows + 1  # header is line 1
                validated, errors = validate_row(
                    record,
                    row_number=row_number,
                    store_ids=store_ids,
                    product_ids=product_ids,
                    max_column_length=settings.max_column_length,
                )
                if validated is None:
                    rejected += 1
                    conn.execute(
                        insert(Rejection).values(
                            run_id=run_id,
                            row_number=row_number,
                            error_code=errors[0].code,
                            field_summary=redact_summary(record, errors),
                        )
                    )
                    continue
                staged.append(
                    {
                        "run_id": run_id,
                        "row_number": row_number,
                        "transaction_id": validated.transaction_id,
                        "line_id": validated.line_id,
                        "store_external_id": validated.store_external_id,
                        "product_external_id": validated.product_external_id,
                        "sold_at": validated.sold_at,
                        "quantity": validated.quantity,
                        "unit_price": validated.unit_price,
                        "discount": validated.discount,
                        "payload_hash": validated.payload_hash,
                    }
                )
            if staged:
                conn.execute(insert(StagingSale), staged)
            if rejected > settings.max_parse_errors:
                raise ImportFailure(
                    f"rejected rows exceeded the parse-error cap of {settings.max_parse_errors}",
                    run_id=run_id,
                )

        if hook:
            hook("after_stage")

        conn.execute(MERGE_STATEMENTS["classify_existing"], {"rid": run_id})
        conn.execute(MERGE_STATEMENTS["classify_within_file"], {"rid": run_id})
        conn.execute(MERGE_STATEMENTS["record_conflicts"], {"rid": run_id})
        counts = conn.execute(MERGE_STATEMENTS["count_staged"], {"rid": run_id}).one()
        duplicate = int(counts.duplicates)
        rejected += int(counts.conflicts)

        inserted = conn.execute(MERGE_STATEMENTS["merge"], {"rid": run_id}).all()
        accepted = len(inserted)
        duplicate += int(counts.pending) - accepted

        if hook:
            hook("after_merge")

        conn.execute(delete(StagingSale).where(StagingSale.run_id == run_id))
        conn.execute(
            update(ImportRun)
            .where(ImportRun.id == run_id)
            .values(
                status=STATUS_COMPLETED,
                finished_at=utcnow(),
                source_row_count=source_rows,
                accepted_count=accepted,
                duplicate_count=duplicate,
                rejected_count=rejected,
                chunk_size=settings.chunk_size,
            )
        )

    return ImportOutcome(
        run_id=run_id,
        status=STATUS_COMPLETED,
        accepted=accepted,
        duplicate=duplicate,
        rejected=rejected,
        source_rows=source_rows,
    )


def _mark_failed(control: Any, run_id: int, exc: BaseException) -> None:
    control.execute(
        update(ImportRun)
        .where(ImportRun.id == run_id)
        .values(
            status=STATUS_FAILED,
            finished_at=utcnow(),
            error_message=f"{type(exc).__name__}: {exc}"[:500],
        )
    )
    control.commit()


def import_file(
    path: str | Path,
    settings: Settings,
    *,
    engine: Engine | None = None,
    fault_hook: FaultHook | None = None,
) -> ImportOutcome:
    """Import one CSV file. Raises :class:`ImportFailure` on a fatal error."""
    source = Path(path)
    if not source.is_file():
        raise ImportFailure(f"{source} is not a readable file")
    digest, size = file_digest(source, settings.max_file_bytes)
    engine = engine or importer_engine(settings)
    hook = fault_hook or _hook_from_env(settings.fault_inject)

    with engine.connect() as control:
        locked = control.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY}
        ).scalar()
        control.commit()
        if not locked:
            raise ImportFailure("another import is already running (advisory lock is held)")
        try:
            run_id = control.execute(
                insert(ImportRun)
                .values(
                    file_sha256=digest,
                    file_name=source.name,
                    file_bytes=size,
                    status=STATUS_RUNNING,
                    started_at=utcnow(),
                    source_row_count=0,
                    accepted_count=0,
                    duplicate_count=0,
                    rejected_count=0,
                    chunk_size=settings.chunk_size,
                )
                .returning(ImportRun.id)
            ).scalar_one()
            control.commit()

            previous = control.execute(
                select(ImportRun.id)
                .where(
                    ImportRun.file_sha256 == digest,
                    ImportRun.status == STATUS_COMPLETED,
                    ImportRun.id != run_id,
                )
                .order_by(ImportRun.id)
                .limit(1)
            ).first()
            if previous is not None:
                message = f"identical file already imported as run {previous.id}"
                control.execute(
                    update(ImportRun)
                    .where(ImportRun.id == run_id)
                    .values(
                        status=STATUS_SKIPPED, finished_at=utcnow(), error_message=message
                    )
                )
                control.commit()
                return ImportOutcome(
                    run_id=run_id, status=STATUS_SKIPPED, skipped=True, error_message=message
                )

            try:
                return _load(engine, run_id, source, settings, hook)
            except Exception as exc:
                _mark_failed(control, run_id, exc)
                raise ImportFailure(str(exc), run_id=run_id) from exc
        finally:
            control.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": ADVISORY_LOCK_KEY})
            control.commit()
