# Threat model

Scope: a local, single-operator batch pipeline for **synthetic** retail data.
There is no public upload endpoint and no customer data.

## Assets

| Asset | Where it lives | Why it matters |
| --- | --- | --- |
| Sales data | `sales_lines` | Business truth; wrong values misstate revenue |
| Import history | `import_runs`, `rejections` | Audit trail for every load |
| Database credentials | environment (`DATAPULSE_*`) | Write access to the pipeline schema |
| Dashboard | Streamlit process | Must never be able to modify data |

## Trust boundaries

1. **Operator shell to CLI.** The operator is trusted; the file is not.
2. **CLI to PostgreSQL.** Two roles: `datapulse_importer` (read/write) and
   `datapulse_dashboard` (read-only views/functions).
3. **PostgreSQL to dashboard.** Read-only by privilege, not by convention.

## Threats and mitigations

| Threat | Mitigation | Evidence |
| --- | --- | --- |
| Malformed or hostile CSV (huge file, endless rows, ragged records) | File-size cap, row cap, parse-error cap, strict header and field-count validation, no dynamic SQL, CSV content is only ever parsed as data | `tests/test_ingest.py` (row cap, parse-error cap, oversized file, malformed header) |
| Silent corruption by a shifted column | Strict field count in the standard-library reader (ADR 0001) | `test_dp_a4_parse_error_is_fatal` |
| Duplicate or conflicting re-import inflating revenue | Business-key uniqueness, payload hash comparison, duplicates skipped, conflicts quarantined | `test_dp_a2_*`, `test_dp_a3_*` |
| Partial load after a crash | One transaction for data and run totals; `FAILED` row written separately; retry path tested with an injected fault | `test_dp_a4_simulated_database_failure_rolls_back` |
| Two imports at once | Session advisory lock; second import refused | `src/datapulse/ingest.py` (`pg_try_advisory_lock`) |
| Dashboard used to write | Separate role with `SELECT` on views and `EXECUTE` on functions only; `CREATE` revoked | `test_dp_a5_dashboard_role_cannot_write` |
| Leak of raw rejected values | `rejections.field_summary` stores lengths and a one-character stub only | `test_rejections_store_redacted_fields` |
| Formula injection through exported CSV | Cells starting with `=`, `+`, `-`, `@`, tab or CR are prefixed with `'` | `test_csv_export_escapes_formula_cells` |
| Credentials in the repository | `.env.example` only; `.env` git-ignored; secrets come from the environment | `.gitignore`, `SECURITY.md` |
| `SECURITY DEFINER` function hijack via `search_path` | Every function pins `SET search_path = public, pg_temp` | `migrations/versions/0002_report_views.py` |

## Explicit non-goals

* No authentication for the CLI: it runs as a local operator. Anyone who can run
  it already has the importer credentials.
* No TLS termination in the Compose stack: PostgreSQL is reachable only on the
  Compose network. For a remote database, set `sslmode=require` in the URLs and
  put the dashboard behind a reverse proxy with TLS.
* No row-level security: single-tenant, single-operator deployment.
* Refunds, VAT and multi-currency are excluded by the specification; the schema
  would need a new column and a new rule, not a silent reinterpretation.

## Residual risks

* The dashboard has no login. It is read-only, but the numbers are visible to
  anyone who can reach the port; keep it on localhost or behind a proxy.
* `SECURITY DEFINER` functions are powerful; a future function without a pinned
  `search_path` would widen the surface. This is called out in ADR 0002.
* The advisory lock is per database. Two different databases importing the same
  file would both accept it; the unique business key still prevents duplicates
  inside each database.
