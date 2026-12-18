"""Report views and parameterized report functions.

Revision ID: 0002_reports
Revises: 0001_initial
Create Date: 2026-12-18

Two access paths exist on purpose:

* plain views for the simple dashboard tiles (a view runs with its owner's
  privileges, so the dashboard role needs no grant on the base tables);
* ``SECURITY DEFINER`` functions with a pinned ``search_path`` for the
  parameterized reports, so the read-only role can filter by date and store
  without ever holding ``SELECT`` on ``sales_lines``.

Dates are aggregated by **UTC date**. The date range is converted to explicit
UTC instants (``AT TIME ZONE 'UTC'``) so the result never depends on the
session's ``TimeZone`` setting.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0002_reports"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VIEWS_SQL = """
CREATE VIEW v_daily_revenue AS
SELECT (sl.sold_at AT TIME ZONE 'UTC')::date AS sales_date,
       sum(sl.line_net)::numeric(16, 2) AS net_revenue,
       count(DISTINCT sl.transaction_id) AS transaction_count,
       count(*) AS line_count
FROM sales_lines AS sl
GROUP BY 1;

CREATE VIEW v_daily_store_revenue AS
SELECT (sl.sold_at AT TIME ZONE 'UTC')::date AS sales_date,
       st.external_id AS store_external_id,
       st.name AS store_name,
       sum(sl.line_net)::numeric(16, 2) AS net_revenue,
       count(DISTINCT sl.transaction_id) AS transaction_count,
       count(*) AS line_count
FROM sales_lines AS sl
JOIN stores AS st ON st.id = sl.store_id
GROUP BY 1, 2, 3;

CREATE VIEW v_category_daily AS
SELECT (sl.sold_at AT TIME ZONE 'UTC')::date AS sales_date,
       p.category,
       sum(sl.line_net)::numeric(16, 2) AS net_revenue,
       sum(sl.quantity)::bigint AS quantity,
       count(*) AS line_count
FROM sales_lines AS sl
JOIN products AS p ON p.id = sl.product_id
GROUP BY 1, 2;

CREATE VIEW v_product_daily AS
SELECT (sl.sold_at AT TIME ZONE 'UTC')::date AS sales_date,
       p.external_id AS product_external_id,
       p.name AS product_name,
       p.category,
       sum(sl.line_net)::numeric(16, 2) AS net_revenue,
       sum(sl.quantity)::bigint AS quantity,
       count(*) AS line_count
FROM sales_lines AS sl
JOIN products AS p ON p.id = sl.product_id
GROUP BY 1, 2, 3, 4;

CREATE VIEW v_import_quality AS
SELECT r.id AS run_id,
       r.status,
       r.file_name,
       r.file_sha256,
       r.started_at,
       r.finished_at,
       r.source_row_count,
       r.accepted_count,
       r.duplicate_count,
       r.rejected_count,
       r.chunk_size,
       r.error_message
FROM import_runs AS r;
"""

FUNCTIONS_SQL = """
CREATE FUNCTION dp_report_totals(p_from date, p_to date)
RETURNS TABLE (
    sales_date date,
    net_revenue numeric(16, 2),
    transaction_count bigint,
    line_count bigint
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    WITH days AS (
        SELECT generate_series(p_from, p_to, interval '1 day')::date AS day
    ), agg AS (
        SELECT (sl.sold_at AT TIME ZONE 'UTC')::date AS day,
               sum(sl.line_net) AS net_revenue,
               count(DISTINCT sl.transaction_id) AS transaction_count,
               count(*) AS line_count
        FROM sales_lines AS sl
        WHERE sl.sold_at >= (p_from::timestamp AT TIME ZONE 'UTC')
          AND sl.sold_at < ((p_to + 1)::timestamp AT TIME ZONE 'UTC')
        GROUP BY 1
    )
    SELECT days.day,
           coalesce(agg.net_revenue, 0)::numeric(16, 2),
           coalesce(agg.transaction_count, 0)::bigint,
           coalesce(agg.line_count, 0)::bigint
    FROM days
    LEFT JOIN agg ON agg.day = days.day
    ORDER BY days.day;
$$;

CREATE FUNCTION dp_report_stores(p_from date, p_to date, p_store text DEFAULT NULL)
RETURNS TABLE (
    sales_date date,
    store_external_id text,
    store_name text,
    net_revenue numeric(16, 2),
    transaction_count bigint,
    line_count bigint
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    WITH days AS (
        SELECT generate_series(p_from, p_to, interval '1 day')::date AS day
    ), selected_stores AS (
        SELECT st.id, st.external_id, st.name
        FROM stores AS st
        WHERE p_store IS NULL OR st.external_id = p_store
    ), agg AS (
        SELECT (sl.sold_at AT TIME ZONE 'UTC')::date AS day,
               sl.store_id,
               sum(sl.line_net) AS net_revenue,
               count(DISTINCT sl.transaction_id) AS transaction_count,
               count(*) AS line_count
        FROM sales_lines AS sl
        WHERE sl.sold_at >= (p_from::timestamp AT TIME ZONE 'UTC')
          AND sl.sold_at < ((p_to + 1)::timestamp AT TIME ZONE 'UTC')
        GROUP BY 1, 2
    )
    SELECT days.day,
           selected_stores.external_id,
           selected_stores.name,
           coalesce(agg.net_revenue, 0)::numeric(16, 2),
           coalesce(agg.transaction_count, 0)::bigint,
           coalesce(agg.line_count, 0)::bigint
    FROM days
    CROSS JOIN selected_stores
    LEFT JOIN agg ON agg.day = days.day AND agg.store_id = selected_stores.id
    ORDER BY days.day, selected_stores.external_id;
$$;

CREATE FUNCTION dp_report_categories(p_from date, p_to date)
RETURNS TABLE (
    sales_date date,
    category text,
    net_revenue numeric(16, 2),
    quantity bigint,
    line_count bigint
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    WITH days AS (
        SELECT generate_series(p_from, p_to, interval '1 day')::date AS day
    ), categories AS (
        SELECT DISTINCT p.category FROM products AS p
    ), agg AS (
        SELECT (sl.sold_at AT TIME ZONE 'UTC')::date AS day,
               p.category,
               sum(sl.line_net) AS net_revenue,
               sum(sl.quantity) AS quantity,
               count(*) AS line_count
        FROM sales_lines AS sl
        JOIN products AS p ON p.id = sl.product_id
        WHERE sl.sold_at >= (p_from::timestamp AT TIME ZONE 'UTC')
          AND sl.sold_at < ((p_to + 1)::timestamp AT TIME ZONE 'UTC')
        GROUP BY 1, 2
    )
    SELECT days.day,
           categories.category,
           coalesce(agg.net_revenue, 0)::numeric(16, 2),
           coalesce(agg.quantity, 0)::bigint,
           coalesce(agg.line_count, 0)::bigint
    FROM days
    CROSS JOIN categories
    LEFT JOIN agg ON agg.day = days.day AND agg.category = categories.category
    ORDER BY days.day, categories.category;
$$;

CREATE FUNCTION dp_report_top_products(
    p_from date,
    p_to date,
    p_store text DEFAULT NULL,
    p_limit integer DEFAULT 5
)
RETURNS TABLE (
    product_id text,
    name text,
    category text,
    net_revenue numeric(16, 2),
    quantity bigint
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT p.external_id,
           p.name,
           p.category,
           sum(sl.line_net)::numeric(16, 2) AS net_revenue,
           sum(sl.quantity)::bigint AS quantity
    FROM sales_lines AS sl
    JOIN products AS p ON p.id = sl.product_id
    JOIN stores AS st ON st.id = sl.store_id
    WHERE sl.sold_at >= (p_from::timestamp AT TIME ZONE 'UTC')
      AND sl.sold_at < ((p_to + 1)::timestamp AT TIME ZONE 'UTC')
      AND (p_store IS NULL OR st.external_id = p_store)
    GROUP BY p.external_id, p.name, p.category
    ORDER BY net_revenue DESC, p.external_id
    LIMIT greatest(p_limit, 0);
$$;

CREATE FUNCTION dp_report_quality()
RETURNS TABLE (
    last_successful_run_id bigint,
    last_successful_finished_at timestamptz,
    total_runs bigint,
    completed_runs bigint,
    failed_runs bigint,
    total_accepted bigint,
    total_duplicates bigint,
    total_rejected bigint,
    rejection_rate numeric
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT (SELECT r.id FROM import_runs AS r WHERE r.status = 'COMPLETED'
             ORDER BY r.finished_at DESC NULLS LAST, r.id DESC LIMIT 1),
           (SELECT r.finished_at FROM import_runs AS r WHERE r.status = 'COMPLETED'
             ORDER BY r.finished_at DESC NULLS LAST, r.id DESC LIMIT 1),
           (SELECT count(*) FROM import_runs),
           (SELECT count(*) FROM import_runs WHERE status = 'COMPLETED'),
           (SELECT count(*) FROM import_runs WHERE status = 'FAILED'),
           (SELECT coalesce(sum(accepted_count), 0) FROM import_runs),
           (SELECT coalesce(sum(duplicate_count), 0) FROM import_runs),
           (SELECT coalesce(sum(rejected_count), 0) FROM import_runs),
           (SELECT CASE
                     WHEN coalesce(sum(accepted_count + duplicate_count + rejected_count), 0) = 0
                     THEN 0::numeric
                     ELSE round(
                         100.0 * sum(rejected_count)
                         / sum(accepted_count + duplicate_count + rejected_count), 2)
                   END
            FROM import_runs);
$$;

CREATE FUNCTION dp_report_rejection_codes(p_run_id bigint DEFAULT NULL)
RETURNS TABLE (error_code text, occurrences bigint)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public, pg_temp
AS $$
    SELECT r.error_code, count(*) AS occurrences
    FROM rejections AS r
    WHERE p_run_id IS NULL OR r.run_id = p_run_id
    GROUP BY r.error_code
    ORDER BY occurrences DESC, r.error_code;
$$;
"""

FUNCTIONS = (
    "dp_report_rejection_codes(bigint)",
    "dp_report_quality()",
    "dp_report_top_products(date, date, text, integer)",
    "dp_report_categories(date, date)",
    "dp_report_stores(date, date, text)",
    "dp_report_totals(date, date)",
)

VIEW_NAMES = (
    "v_import_quality",
    "v_product_daily",
    "v_category_daily",
    "v_daily_store_revenue",
    "v_daily_revenue",
)


def upgrade() -> None:
    op.execute(VIEWS_SQL)
    op.execute(FUNCTIONS_SQL)


def downgrade() -> None:
    for signature in FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {signature}")
    for view in VIEW_NAMES:
        op.execute(f"DROP VIEW IF EXISTS {view}")
