# DataPulse

Retail data quality and analytics pipeline: validate daily transaction CSVs,
quarantine what is broken, never import the same sale twice, and publish
trustworthy daily metrics.

**Deutsche Kurzfassung:** DataPulse ist eine ETL-Strecke in Python, die tägliche
Transaktionsdaten eines fiktiven Einzelhändlers prüft und in PostgreSQL für
Auswertungen bereitstellt. Ungültige Zeilen werden mit Zeilennummer und
Fehlercode aussortiert, Duplikate erkannt, Geldbeträge als `NUMERIC` geführt.
Ein schreibgeschütztes Dashboard zeigt Tageskennzahlen und Datenqualität.
Ausführlich auf Deutsch: [README.de.md](README.de.md).

## 1. Problem and audience

A retailer receives one CSV per day from its point-of-sale system. The files
contain invalid rows, duplicated lines and missing values, so the numbers
management sees are neither complete nor reproducible. Nobody can answer
"how much did we sell on Tuesday, and can I trust that number?" without opening
a spreadsheet.

DataPulse is for the operator who imports the file and for the manager who reads
the numbers: every import is a recorded run with a file hash and counts, every
rejected row keeps its line number and reason, and re-importing the same data
cannot inflate revenue.

## 2. Demo

**Public link (opens on a phone): <https://adelnomsan-cyber.github.io/datapulse-etl/>**

The page opens with a working **Try it** box: drop a sales CSV (or use the
sample) and it tells you what an import would accept, skip as a duplicate and
quarantine, with line numbers and reasons. That box runs `datapulse check` - the
repository's own validator - in the browser through Pyodide, so your file is
never uploaded. The rest of the page is a static snapshot of a real run: the
daily numbers, the top products, the acceptance results and the screenshots,
generated from the JSON export of the pipeline itself. The Streamlit dashboard
is **local only**: it needs PostgreSQL, and a hosted instance is not part of
this repository. Start it with
`./scripts/demo_local.sh` (one command, no Docker) or `docker compose up`.

![DataPulse dashboard](screenshots/dashboard.png)

More detail in [`docs/demo.md`](docs/demo.md) and
[`screenshots/definitions.png`](screenshots/definitions.png).

## 3. Main features and scope

| Requirement | What is implemented |
| --- | --- |
| DP-01 deterministic fixtures | `datapulse generate --seed 42` writes a CSV plus a manifest with the expected counts and totals; the same seed produces byte-identical files |
| DP-02 import and validation | header contract, id formats and length, quantity, `Decimal` money with at most two decimals, ISO-8601 timestamps with timezone converted to UTC, reference-list checks, run statistics |
| DP-03 storage and quarantine | normalized tables, rejected rows with row number and error code, duplicate detection, re-import without duplicates |
| DP-02b dry run | `datapulse check FILE` validates a file with no database at all and reports what an import would accept, skip and quarantine, with line numbers and reasons |
| DP-04 reporting | daily net sales, transaction count, top products, category trends, data-quality report, date and store filters, CSV/JSON export |
| DP-05 dashboard | last successful import, quality indicators, charts, an explicit no-data state, formula definitions and timezone |

Out of scope by specification: VAT, refunds/returns, multi-currency.

## 4. Architecture and trade-offs

```mermaid
flowchart LR
    CSV[CSV file] --> V[Validate and normalize]
    V -->|invalid| R[(rejections)]
    V -->|valid| S[(staging_sales)]
    S --> C{duplicate / conflict / new}
    C --> M[Atomic merge]
    M --> T[(sales_lines)]
    T --> VW[views and report functions]
    VW --> D[read-only dashboard]
```

* One transaction for data and run totals, a separately committed `FAILED` row
  on error, and an advisory lock so two imports cannot interleave.
* `line_net` is a stored generated column, so the reported metric cannot drift
  from the stored quantity, price and discount.
* The dashboard connects with a role that holds `SELECT` on views and `EXECUTE`
  on report functions only. See [ADR 0002](docs/adr/0002-read-only-reporting.md).
* The CSV is framed with the standard-library reader instead of the pandas
  parser, because pandas silently drops or shifts an extra field. See
  [ADR 0001](docs/adr/0001-ingestion-framing.md).
* Full design: [`docs/architecture.md`](docs/architecture.md).

## 5. Stack and exact versions

| Component | Version |
| --- | --- |
| Python | 3.12.16 |
| PostgreSQL | 16 (Compose image `postgres:16.4`; tested against 16.2) |
| pandas | 3.1.2 |
| SQLAlchemy | 2.1.10 |
| psycopg | 3.3.10 (`psycopg[binary]`) |
| Alembic | 1.20.1 |
| Typer | 0.29.4 |
| Streamlit | 1.68.0 |
| plotly | 7.2.0 |
| pytest | 9.2.0 |
| Ruff | 0.17.8 |

Dependencies are pinned in [`requirements.txt`](requirements.txt) and
[`requirements-dev.txt`](requirements-dev.txt); the runtime is pinned in
`pyproject.toml` (`requires-python = ">=3.12,<3.13"`) and in the `Dockerfile`.

## 6. Quick start and sample data

With Docker:

```bash
cp .env.example .env        # set DATAPULSE_IMPORTER_PASSWORD and DATAPULSE_DASHBOARD_PASSWORD
docker compose up -d db
docker compose run --rm migrate
docker compose run --rm cli generate --seed 42
docker compose run --rm cli import fixtures/sample_sales.csv
docker compose up -d dashboard        # http://localhost:8501
```

Without Docker (embedded PostgreSQL; this is the path the screenshots came from):

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pip install --no-deps -e .
./scripts/demo_local.sh
```

Then:

```bash
datapulse check fixtures/sample_sales.csv     # dry run: no database needed
datapulse generate --seed 42 --lines 400 --invalid 8 --duplicates 6 \
  --out fixtures/generated/sample_sales.csv
datapulse import fixtures/generated/sample_sales.csv
datapulse report --from 2026-01-05 --to 2026-01-11
```

`datapulse check` reads the file with the importer's own framing rules, header
contract and row validation, and predicts the counts, the revenue and the daily
totals before anything touches the database. It exits `0` when the file could be
imported and `1` when the file itself would be refused.

Sample data is synthetic and generated from the seed; the repository contains no
customer data.

## 7. Tests and CI

```bash
ruff check .
pytest -v                 # 71 tests, including the 100k-row benchmark
pytest -m "not benchmark" # skip the 100k run for a fast loop
alembic upgrade head      # migration smoke test
```

CI runs on every push and pull request: Ruff, migration up/down/up, then the
full suite on a PostgreSQL 16 service container (`.github/workflows/ci.yml`).
Results from the last local run are recorded in
[`docs/test-report.md`](docs/test-report.md): 71 passed in 44.8 s, with the
acceptance matrix DP-A1 to DP-A6 mapped to individual tests.

## 8. Security and privacy

* No public upload endpoint: the CLI is a local operator tool with file-size,
  row-count and parse-error caps.
* Two database roles, least privilege; the dashboard role cannot write (proven
  by `test_dp_a5_dashboard_role_cannot_write`).
* Rejected rows are stored redacted (lengths and a one-character stub), never
  as raw payload.
* Exported CSV cells that start with `=`, `+`, `-`, `@`, tab or CR are escaped
  against formula injection.
* Secrets come from the environment; `.env` is git-ignored and `.env.example`
  contains placeholders only.
* Threat model and residual risks: [`docs/threat-model.md`](docs/threat-model.md).
  Security reports: see [`SECURITY.md`](SECURITY.md).

## 9. Known limitations and roadmap

* **Compose is unverified here.** The build environment had no Docker daemon;
  the Compose path is written but was not executed. The venv path was.
* **No hosted interactive instance.** The public link is a static snapshot;
  running the dashboard needs PostgreSQL, which is not hosted here.
* **No authentication on the dashboard.** It is read-only, but anyone who can
  reach the port can read the numbers. Put it behind a proxy or keep it local.
* **The advisory lock is per database**, not cluster-wide.
* **Single currency, no refunds, no VAT** - by specification, not by oversight.
* **The dashboard is read-only by design**; edits happen through the CLI.
* Roadmap: incremental file watcher, scheduled imports, Parquet export,
  per-role row-level security if the deployment ever becomes multi-tenant.

## 10. License, authorship and credits

MIT - see [`LICENSE`](LICENSE).

Built by **Adel Mohamed Eid** as a portfolio project for the German
*Fachinformatiker/in* application (direction: Daten- und Prozessanalyse). The
requirements and the acceptance matrix come from the *IT Ausbildung Portfolio
Blueprints* specification (December 2026). The implementation, tests and
measurements were produced with AI assistance (Instinct); every number in
[`docs/performance.md`](docs/performance.md) comes from a run of the commands
shown there, and the flows are reproducible with the commands in section 6.

Third-party credits: PostgreSQL, pandas, SQLAlchemy, psycopg, Alembic, Typer,
Streamlit, plotly, pytest and Ruff, all under their respective open-source
licenses. No code was copied from other projects.
