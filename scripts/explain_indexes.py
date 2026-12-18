"""Record before/after index measurements with EXPLAIN (ANALYZE, BUFFERS).

    python scripts/explain_indexes.py "$DATAPULSE_ADMIN_URL"

Runs one representative dashboard query three times: with the
``sales_lines(sold_at, store_id)`` index dropped, after recreating it, and
(once the cache is warm) again. The output is the evidence quoted in
``docs/performance.md``.
"""

from __future__ import annotations

import sys

from sqlalchemy import create_engine, text

# A wide range (4 of 7 days) and a narrow one (4 hours of one night): the
# index is expected to help the narrow query only, and the measurement says so.
QUERIES = {
    "wide range, 4 days": """
        SELECT sum(sl.line_net) AS net_revenue,
               count(DISTINCT sl.transaction_id) AS transaction_count,
               count(*) AS line_count
        FROM sales_lines AS sl
        JOIN stores AS st ON st.id = sl.store_id
        WHERE sl.sold_at >= '2026-01-05T00:00:00+00:00'
          AND sl.sold_at <  '2026-01-09T00:00:00+00:00'
          AND st.external_id = 'S003'
    """,
    "narrow range, 4 hours": """
        SELECT sum(sl.line_net) AS net_revenue,
               count(DISTINCT sl.transaction_id) AS transaction_count,
               count(*) AS line_count
        FROM sales_lines AS sl
        JOIN stores AS st ON st.id = sl.store_id
        WHERE sl.sold_at >= '2026-01-06T18:00:00+00:00'
          AND sl.sold_at <  '2026-01-06T22:00:00+00:00'
          AND st.external_id = 'S003'
    """,
}


def run(engine, label: str) -> None:
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT count(*) FROM sales_lines")).scalar()
        for name, query in QUERIES.items():
            plan = "\n".join(
                row[0] for row in conn.execute(text(f"EXPLAIN (ANALYZE, BUFFERS) {query}"))
            )
            print(f"\n#### {label} - {name} (table rows: {rows})\n")
            print("```")
            print(plan)
            print("```")


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: explain_indexes.py DATABASE_URL", file=sys.stderr)
        return 2
    engine = create_engine(argv[1], future=True)
    with engine.begin() as conn:
        conn.execute(text("DROP INDEX IF EXISTS ix_sales_lines_sold_at_store_id"))
    run(engine, "Before: without sales_lines(sold_at, store_id)")
    with engine.begin() as conn:
        conn.execute(
            text("CREATE INDEX ix_sales_lines_sold_at_store_id ON sales_lines (sold_at, store_id)")
        )
        conn.execute(text("ANALYZE sales_lines"))
    run(engine, "After: with sales_lines(sold_at, store_id)")
    run(engine, "After, warm cache")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
