"""Initial schema: reference data, import runs, sales lines, rejections, staging.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-18
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from datapulse.reference import PRODUCTS, STORES

revision: str = "0001_initial"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "stores",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("external_id", sa.String(20), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
    )
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("external_id", sa.String(20), nullable=False, unique=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("category", sa.String(60), nullable=False),
    )
    op.create_table(
        "import_runs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("file_sha256", sa.String(64), nullable=False),
        sa.Column("file_name", sa.String(255), nullable=False),
        sa.Column("file_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("accepted_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("duplicate_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("rejected_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("chunk_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "status IN ('RUNNING', 'COMPLETED', 'FAILED', 'SKIPPED')",
            name="ck_import_runs_status",
        ),
    )
    op.create_index("ix_import_runs_file_sha256", "import_runs", ["file_sha256"])
    op.create_index("ix_import_runs_started_at", "import_runs", ["started_at"])

    op.create_table(
        "sales_lines",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("transaction_id", sa.String(80), nullable=False),
        sa.Column("line_id", sa.String(80), nullable=False),
        sa.Column("store_id", sa.Integer(), sa.ForeignKey("stores.id"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id"), nullable=False),
        sa.Column("sold_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("discount", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "line_net",
            sa.Numeric(14, 2),
            sa.Computed("quantity * unit_price - discount", persisted=True),
            nullable=False,
        ),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("run_id", sa.BigInteger(), sa.ForeignKey("import_runs.id"), nullable=False),
        sa.Column(
            "imported_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("transaction_id", "line_id", name="uq_sales_lines_business_key"),
        sa.CheckConstraint("quantity > 0", name="ck_sales_lines_quantity_positive"),
        sa.CheckConstraint(
            "unit_price >= 0 AND discount >= 0", name="ck_sales_lines_money_nonnegative"
        ),
        sa.CheckConstraint(
            "discount <= quantity * unit_price", name="ck_sales_lines_discount_within_gross"
        ),
    )
    op.create_index("ix_sales_lines_sold_at_store_id", "sales_lines", ["sold_at", "store_id"])
    op.create_index("ix_sales_lines_product_id", "sales_lines", ["product_id"])

    op.create_table(
        "rejections",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("run_id", sa.BigInteger(), sa.ForeignKey("import_runs.id"), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(40), nullable=False),
        sa.Column("field_summary", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_rejections_run_id_error_code", "rejections", ["run_id", "error_code"])

    op.create_table(
        "staging_sales",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("run_id", sa.BigInteger(), sa.ForeignKey("import_runs.id"), nullable=False),
        sa.Column("row_number", sa.Integer(), nullable=False),
        sa.Column("transaction_id", sa.String(80), nullable=False),
        sa.Column("line_id", sa.String(80), nullable=False),
        sa.Column("store_external_id", sa.String(20), nullable=False),
        sa.Column("product_external_id", sa.String(20), nullable=False),
        sa.Column("sold_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("discount", sa.Numeric(12, 2), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("resolution", sa.String(12), nullable=True),
        sa.CheckConstraint(
            "resolution IS NULL OR resolution IN ('duplicate', 'conflict')",
            name="ck_staging_sales_resolution",
        ),
    )
    op.create_index(
        "ix_staging_sales_run_key", "staging_sales", ["run_id", "transaction_id", "line_id"]
    )

    stores = sa.table(
        "stores",
        sa.column("external_id", sa.String),
        sa.column("name", sa.String),
    )
    op.bulk_insert(stores, [{"external_id": sid, "name": name} for sid, name in STORES])

    products = sa.table(
        "products",
        sa.column("external_id", sa.String),
        sa.column("name", sa.String),
        sa.column("category", sa.String),
    )
    op.bulk_insert(
        products,
        [
            {"external_id": pid, "name": name, "category": category}
            for pid, name, category in PRODUCTS
        ],
    )


def downgrade() -> None:
    op.drop_table("staging_sales")
    op.drop_table("rejections")
    op.drop_table("sales_lines")
    op.drop_table("import_runs")
    op.drop_table("products")
    op.drop_table("stores")
