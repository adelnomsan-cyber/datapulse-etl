"""SQLAlchemy models: normalized storage for the retail pipeline.

Money is stored as ``NUMERIC`` and handled as :class:`decimal.Decimal` in
Python. Binary floats are never used for financial values.

``sales_lines.line_net`` is a stored generated column, so the reported metric
cannot drift from the stored quantity, price and discount.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

STATUS_RUNNING = "RUNNING"
STATUS_COMPLETED = "COMPLETED"
STATUS_FAILED = "FAILED"
STATUS_SKIPPED = "SKIPPED"
RUN_STATUSES = (STATUS_RUNNING, STATUS_COMPLETED, STATUS_FAILED, STATUS_SKIPPED)


class Base(DeclarativeBase):
    pass


class Store(Base):
    __tablename__ = "stores"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    external_id: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    external_id: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False)


class ImportRun(Base):
    __tablename__ = "import_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RUNNING', 'COMPLETED', 'FAILED', 'SKIPPED')",
            name="ck_import_runs_status",
        ),
        Index("ix_import_runs_file_sha256", "file_sha256"),
        Index("ix_import_runs_started_at", "started_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    accepted_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunk_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message: Mapped[str | None] = mapped_column(Text)


class SalesLine(Base):
    __tablename__ = "sales_lines"
    __table_args__ = (
        UniqueConstraint("transaction_id", "line_id", name="uq_sales_lines_business_key"),
        Index("ix_sales_lines_sold_at_store_id", "sold_at", "store_id"),
        Index("ix_sales_lines_product_id", "product_id"),
        CheckConstraint("quantity > 0", name="ck_sales_lines_quantity_positive"),
        CheckConstraint(
            "unit_price >= 0 AND discount >= 0", name="ck_sales_lines_money_nonnegative"
        ),
        CheckConstraint(
            "discount <= quantity * unit_price", name="ck_sales_lines_discount_within_gross"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    transaction_id: Mapped[str] = mapped_column(String(80), nullable=False)
    line_id: Mapped[str] = mapped_column(String(80), nullable=False)
    store_id: Mapped[int] = mapped_column(ForeignKey("stores.id"), nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), nullable=False)
    sold_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    line_net: Mapped[Decimal] = mapped_column(
        Numeric(14, 2),
        Computed("quantity * unit_price - discount", persisted=True),
        nullable=False,
    )
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[int] = mapped_column(ForeignKey("import_runs.id"), nullable=False)
    imported_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Rejection(Base):
    __tablename__ = "rejections"
    __table_args__ = (Index("ix_rejections_run_id_error_code", "run_id", "error_code"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("import_runs.id"), nullable=False)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    error_code: Mapped[str] = mapped_column(String(40), nullable=False)
    field_summary: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class StagingSale(Base):
    """Per-run staging area.

    Rows land here first, are classified (accepted / duplicate / conflicting)
    inside the same transaction as the merge, and are deleted before commit.
    """

    __tablename__ = "staging_sales"
    __table_args__ = (
        Index("ix_staging_sales_run_key", "run_id", "transaction_id", "line_id"),
        CheckConstraint(
            "resolution IS NULL OR resolution IN ('duplicate', 'conflict')",
            name="ck_staging_sales_resolution",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("import_runs.id"), nullable=False)
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    transaction_id: Mapped[str] = mapped_column(String(80), nullable=False)
    line_id: Mapped[str] = mapped_column(String(80), nullable=False)
    store_external_id: Mapped[str] = mapped_column(String(20), nullable=False)
    product_external_id: Mapped[str] = mapped_column(String(20), nullable=False)
    sold_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    discount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    resolution: Mapped[str | None] = mapped_column(String(12))
