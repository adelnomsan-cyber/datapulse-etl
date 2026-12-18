# Architecture

DataPulse is a batch pipeline: a CSV file lands, is validated and normalized,
deduplicated against what is already stored, merged in one transaction, and
exposed through SQL views/functions to a read-only dashboard.

```mermaid
flowchart LR
    A[CSV file<br/>operator-provided] --> C[Validate and normalize<br/>header, ids, quantity,<br/>Decimal money, ISO-8601 to UTC]
    A --> B[generate<br/>deterministic fixture]
    B --> A
    C -->|invalid row| R[(rejections<br/>row_number, error_code,<br/>redacted summary)]
    C -->|valid row| S[(staging_sales<br/>per run)]
    S --> D{Classify}
    D -->|same key, same payload| DUP[duplicate<br/>skipped]
    D -->|same key, different payload| R
    D -->|new key| E[Atomic merge<br/>ON CONFLICT DO NOTHING]
    E --> F[(sales_lines<br/>NUMERIC, generated line_net)]
    F --> G[SQL views<br/>and report functions]
    G --> H[CLI report<br/>table / CSV / JSON]
    G --> I[Streamlit dashboard<br/>read-only role]
    J[(import_runs<br/>sha256, status, counts)] --- C
    J --- E
```

## Components

| Path | Responsibility |
| --- | --- |
| `src/datapulse/cli.py` | Typer entry points: `generate`, `import`, `report`, `db upgrade`, `db roles`, `benchmark`, `ping` |
| `src/datapulse/generate.py` | Deterministic fixture generator and expected-totals manifest (DP-01) |
| `src/datapulse/validate.py` | Header and row validation, canonical payload hash, redaction (DP-02) |
| `src/datapulse/ingest.py` | Chunked read, staging, duplicate/conflict classification, atomic merge, run bookkeeping (DP-02/03) |
| `src/datapulse/reports.py` | Read-only aggregate queries, CSV/JSON export, formula-injection escaping (DP-04) |
| `src/datapulse/roles.py` | Creates the importer and read-only dashboard roles with least privilege |
| `src/datapulse/models.py` | SQLAlchemy models mirroring the migration |
| `migrations/versions/0001_initial_schema.py` | Tables, constraints, indexes, seeded reference data |
| `migrations/versions/0002_report_views.py` | Report views and parameterized report functions |
| `dashboard/app.py` | Streamlit dashboard on the read-only role (DP-05) |
| `scripts/` | Local demo helpers (embedded PostgreSQL, URL helper, EXPLAIN measurement) |

## Data model

| Table | Key columns | Notes |
| --- | --- | --- |
| `stores` | `external_id` unique | 5 seeded stores |
| `products` | `external_id` unique, `category` | 20 seeded products in 5 categories |
| `import_runs` | `file_sha256`, `status`, `started_at`, `finished_at`, counts | One row per attempt, committed **before** data is touched |
| `sales_lines` | unique `(transaction_id, line_id)`, FK store/product, `sold_at` UTC, `quantity`, `unit_price`, `discount` `NUMERIC(12,2)`, generated `line_net`, `payload_hash`, `run_id` | Indexes: `(sold_at, store_id)`, `(product_id)` |
| `rejections` | `run_id`, `row_number`, `error_code`, `field_summary` JSONB | Redacted: lengths and a one-character stub, never the payload |
| `staging_sales` | `run_id`, business key, payload hash, `resolution` | Emptied before commit; a failed run leaves nothing behind |

Views: `v_daily_revenue`, `v_daily_store_revenue`, `v_category_daily`,
`v_product_daily`, `v_import_quality`.

Functions (all `STABLE`, `SECURITY DEFINER`, pinned `search_path`):
`dp_report_totals`, `dp_report_stores`, `dp_report_categories`,
`dp_report_top_products`, `dp_report_quality`, `dp_report_rejection_codes`.

## Import sequence

1. File size check, then SHA-256 over the whole file.
2. Advisory lock (`pg_try_advisory_lock`): a second concurrent import is
   refused, not queued.
3. `import_runs` row inserted as `RUNNING` and **committed**, so a crash is
   visible instead of silent.
4. If a `COMPLETED` run already has the same hash: mark `SKIPPED` and stop.
5. Read in chunks of `DATAPULSE_CHUNK_SIZE` (default 20 000) with a strict
   field-count check; validate each row; insert valid rows into `staging_sales`
   and invalid ones into `rejections`, inside the data transaction.
6. Classify staged rows: duplicate (same key, same payload), conflict (same
   key, different payload), or new.
7. Merge new rows with `ON CONFLICT (transaction_id, line_id) DO NOTHING`; the
   number of inserted rows is the accepted count.
8. Update the run row (`COMPLETED`, counts, `finished_at`) and commit the whole
   transaction. Any exception rolls the data back and the run is marked
   `FAILED` in a separate transaction.

## Aggregation rules

* `line_net = quantity * unit_price - discount`, computed by a stored generated
  column so the metric cannot drift from the stored inputs.
* Revenue = `sum(line_net)`. Transaction count = `count(distinct transaction_id)`.
* Dates are grouped by **UTC date**; range boundaries are converted with
  `AT TIME ZONE 'UTC'`, never through the session `TimeZone`.
* Days and category/store combinations without sales are returned as `0`, not
  omitted.
* VAT, refunds and multi-currency are out of scope (see `docs/adr/`).
