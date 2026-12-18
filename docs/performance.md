# Measured performance

All numbers below were produced on the machine that built this repository
(Linux x86_64, Python 3.12.16, PostgreSQL 16.2, one shared vCPU) with the
commands shown. They are measurements, not targets.

## 100,000-line import

```bash
DATAPULSE_IMPORTER_URL=... datapulse benchmark --lines 100000 --chunk-size 20000
```

| Metric | Value |
| --- | --- |
| Rows read from the file | 102,000 (100,000 valid, 1,000 duplicates, 1,000 invalid) |
| Accepted sales lines | 100,000 |
| Distinct transactions | 55,448 |
| Net revenue | 156,202,093.45 EUR |
| Wall clock | 20.09 s |
| Throughput | 5,078 rows/s |
| Peak Python heap (`tracemalloc`) | 47.65 MB |
| Peak process RSS | 325.45 MB |

Accuracy was checked against the fixture manifest produced by
`datapulse generate`, not against the importer's own output:

```json
"checks": {
  "accepted":          {"expected": 100000,         "actual": 100000},
  "transaction_count": {"expected": 55448,          "actual": 55448},
  "net_revenue":       {"expected": "156202093.45", "actual": "156202093.45"},
  "duplicate":         {"expected": 1000,           "actual": 1000},
  "rejected":          {"expected": 1000,           "actual": 1000}
}
```

The heap figure is what bounded chunking buys: 102,000 rows flow through a
20,000-row window, so the Python heap stays around 48 MB regardless of file
size. RSS is higher because of the PostgreSQL driver and pandas' allocator.

## Index measurement: `sales_lines(sold_at, store_id)`

`python scripts/explain_indexes.py "$DATABASE_URL"` drops the index, measures,
recreates it, and measures again on the same 100,000-row table.

| Query | Without index | With index | Plan change |
| --- | --- | --- | --- |
| Wide range (4 of 7 days, 57,148 rows) | 15.62 ms | 14.63 ms | none: sequential scan both times |
| Narrow range (4 hours, about 2,000 rows) | 6.72 ms | 0.61 ms | sequential scan to index scan, about 11x faster |

Conclusion, stated plainly: the composite index earns its keep for narrow date
windows (the dashboard's default view) and does **not** help a query that
touches most of the table, where PostgreSQL correctly prefers a sequential scan.

```sql
-- with index, narrow range
Aggregate  (cost=... rows=1) (actual time=0.596..0.598 rows=1 loops=1)
  ->  Index Scan using ix_sales_lines_sold_at_store_id on sales_lines sl
        Index Cond: ((sold_at >= ...) AND (sold_at < ...))
Execution Time: 0.607 ms
```
