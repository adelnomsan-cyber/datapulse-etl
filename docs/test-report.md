# Test report

## Environment

| Item | Value |
| --- | --- |
| Date | 2026-12-18 |
| OS | Linux x86_64 (container) |
| Python | 3.12.16 |
| PostgreSQL | 16.2 |
| pandas | 3.1.2 |
| SQLAlchemy | 2.1.10 |
| psycopg | 3.3.10 (binary) |
| Alembic | 1.20.1 |
| Typer | 0.29.4 |
| Streamlit | 1.68.0 |
| pytest | 9.2.0 |
| Ruff | 0.17.8 |

Database for the run: a throw-away PostgreSQL instance, migrations applied with
`alembic upgrade head`, both roles created with `datapulse db roles`.

## Result

```
$ ruff check .
All checks passed!

$ pytest -v
71 passed, 1 warning in 44.80s
```

| Test module | Tests | What it covers |
| --- | --- | --- |
| `tests/test_validate.py` | 28 | Header contract, ids, quantities, Decimal money, timestamps and timezones, discount rule, payload-hash stability, redaction |
| `tests/test_generate.py` | 6 | Byte-identical fixtures per seed, manifest counts, totals recomputable from the CSV, sorting |
| `tests/test_ingest.py` | 13 | DP-A1 to DP-A4: counts, idempotency, conflicts, rollback, retry, caps, redaction, NUMERIC storage |
| `tests/test_reports.py` | 8 | DP-A5: exact decimal totals, UTC date boundary, read-only role, filters, zero-fill, quality, CSV escaping |
| `tests/test_cli.py` | 4 | End-to-end CLI path, failure exit code, missing configuration, connectivity check |
| `tests/test_migrations.py` | 1 | Upgrade to head, objects present, downgrade to base |
| `tests/test_benchmark.py` | 1 | DP-A6: 100,000 rows with recorded time, memory and accuracy |
| `tests/test_preview.py` | 10 | `datapulse check` dry run: agrees with the fixture manifest on counts, revenue and per-day totals, line numbers and reasons, duplicates versus conflicts, header and framing refusals, caps, no database needed |

## Acceptance matrix

| ID | Criterion | Test | Result |
| --- | --- | --- | --- |
| DP-A1 | 100 valid, 5 invalid, 5 duplicate lines produce exact counts | `test_dp_a1_counts_match_the_manifest` | Pass: `accepted=100, duplicate=5, rejected=5, source_rows=110`; revenue equals the manifest to the cent |
| DP-A2 | Reimport identical and reordered files: no duplicate sales, no inflated revenue | `test_dp_a2_reimport_is_idempotent` | Pass: identical file `SKIPPED`; reordered file `accepted=0, duplicate=105, rejected=5`; revenue unchanged |
| DP-A3 | Conflicting duplicate key quarantined, original row unchanged | `test_dp_a3_conflicting_duplicate_is_quarantined` | Pass: `E_CONFLICTING_DUPLICATE` recorded; original `quantity` and `line_net` unchanged |
| DP-A4 | Malformed CSV or DB failure rolls back; run marked failed; retry succeeds | `test_dp_a4_malformed_header_rolls_back_and_retry_succeeds`, `test_dp_a4_parse_error_is_fatal`, `test_dp_a4_simulated_database_failure_rolls_back`, `test_dp_a4_fault_after_merge_rolls_back_inserted_rows` | Pass: `sales_lines=0`, `staging_sales=0`, run `FAILED`, retry `COMPLETED` with 100 rows |
| DP-A5 | Exact decimal and date-boundary totals; dashboard role cannot write | `test_dp_a5_decimal_and_date_boundary_totals`, `test_dp_a5_dashboard_role_cannot_write`, `test_dp_a5_dashboard_role_can_read_views_and_functions` | Pass: `3 x 19.99 - 0.01 = 59.96`; UTC day split `72.26` / `10.00`; `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `CREATE TABLE` all `permission denied` |
| DP-A6 | 100k-row benchmark and clean-checkout CI produce reproducible evidence | `test_100k_rows_are_processed_accurately` | Pass: 100,000 accepted in 20.09 s, 47.65 MB peak heap, totals exactly equal to the manifest |

Additional failure-path tests: row cap, parse-error cap, oversized file,
intra-file conflict, reversed report range.

The dry run is tested against the same manifest the importer is tested against:
`test_preview_matches_the_fixture_manifest` asserts that `preview_csv` predicts
the accepted, duplicate and rejected counts, the net revenue and every per-day
total of the generated fixture exactly, so `datapulse check` cannot drift away
from `datapulse import`.

## Command-line evidence (demo database, 400-line fixture)

```
$ datapulse generate --seed 42 --lines 400 --invalid 8 --duplicates 6 \
    --out fixtures/generated/sample_sales.csv
rows:     414 (valid 400, invalid 8, duplicate 6)
expected: accepted 400, duplicate 6, rejected 8, net revenue 630401.46 EUR

$ datapulse import fixtures/generated/sample_sales.csv
run 1: COMPLETED
  rows=414 accepted=400 duplicate=6 rejected=8

$ datapulse import fixtures/generated/sample_sales.csv      # identical file
run 2: SKIPPED
  skipped: identical file already imported as run 1

$ datapulse import /tmp/reordered.csv                        # same rows, shuffled
run 3: COMPLETED
  rows=414 accepted=0 duplicate=406 rejected=8

$ datapulse report --from 2026-01-05 --to 2026-01-11
  sales_date  net_revenue  transaction_count  line_count
  2026-01-05  76045.25     46                 48
  ...
  2026-01-11  119672.97    61                 68
Data quality
  runs=3 completed=2 failed=0 rejected=16 rejection_rate=1.93
```

Net revenue after the reordered import is still 630,401.46 EUR: the duplicates
were skipped, not counted twice.

## Not covered by this report

* `compose.yaml` was **not executed**: the build environment has no Docker
  daemon. The Compose path is written and reviewed but unverified here; the
  local venv path in `docs/demo.md` is the one that was run.
* The GitHub Actions workflow is committed, but its first run happens on the
  first push. The same commands (ruff, migration smoke test, pytest) were run
  locally with the same Python and PostgreSQL major versions.
* No load test beyond 100,000 lines, and no concurrency test with two parallel
  importers (the advisory lock path is exercised only in its refusal branch).
