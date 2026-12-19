# Demo

Three ways in, in order of effort:

1. **Nothing installed**: open <https://adelnomsan-cyber.github.io/datapulse-etl/>
   and use the *Try it* box. It runs `datapulse check` - the repository's own
   validator - in the browser, so you can drop a CSV and see what an import
   would accept, skip and quarantine. No upload, no account, no database.
2. **Compose**, if you have Docker.
3. **A local virtual environment** with an embedded PostgreSQL, no Docker
   needed. This is the path the screenshots come from.

The rest of this page is 2 and 3.

## Try it locally, without a database

```bash
datapulse check fixtures/sample_sales.csv          # the human-readable report
datapulse check fixtures/sample_sales.csv --json   # the same, for a script
```

Exit code `0` means the file could be imported (quarantined rows are reported,
not fatal); exit code `1` means the file itself would be refused - a broken
header, a record with the wrong number of fields, or a file over the row cap.

## Local, no Docker

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pip install --no-deps -e .
./scripts/demo_local.sh
```

The script starts an embedded PostgreSQL under `.pgdata`, applies the
migrations, creates the two roles, generates a 400-line fixture, imports it,
prints a report and serves the dashboard at <http://localhost:8501>.

Manual equivalent, step by step:

```bash
export DATAPULSE_ADMIN_URL=$(python scripts/embedded_pg.py .pgdata | tail -1)
export DATAPULSE_IMPORTER_PASSWORD=demo-importer-password
export DATAPULSE_DASHBOARD_PASSWORD=demo-dashboard-password
datapulse db upgrade
datapulse db roles

export DATAPULSE_IMPORTER_URL=$(python scripts/url_for.py "$DATAPULSE_ADMIN_URL" \
  datapulse_importer "$DATAPULSE_IMPORTER_PASSWORD")
export DATAPULSE_REPORT_URL=$(python scripts/url_for.py "$DATAPULSE_ADMIN_URL" \
  datapulse_dashboard "$DATAPULSE_DASHBOARD_PASSWORD")

datapulse generate --seed 42 --lines 400 --invalid 8 --duplicates 6 \
  --out fixtures/generated/sample_sales.csv
datapulse import fixtures/generated/sample_sales.csv
datapulse report --from 2026-01-05 --to 2026-01-11
streamlit run dashboard/app.py
```

## Docker Compose

```bash
cp .env.example .env      # set the two role passwords
docker compose up -d db
docker compose run --rm migrate
docker compose run --rm cli generate --seed 42
docker compose run --rm cli import fixtures/sample_sales.csv
docker compose up -d dashboard      # http://localhost:8501
```

## What to look at (2 minutes)

1. **Import** prints the run id and the counts: accepted, duplicate, rejected.
2. **Import the same file again**: the run is `SKIPPED` because the SHA-256
   matches a completed run.
3. **Shuffle the same rows into a new file and import**: accepted 0, every row
   classified as a duplicate, and the revenue on the dashboard does not move.
4. **Change one quantity in a known row** and import: that row is rejected as
   `E_CONFLICTING_DUPLICATE`; the original line is untouched.
5. **Dashboard**: last successful import, quality indicators, revenue per day
   (UTC), category trend, top products, and the formula definitions at the
   bottom of the page.

## Screenshots

| File | Shows |
| --- | --- |
| `screenshots/dashboard.png` | Full dashboard with 400 imported lines: metrics, revenue chart, category trend, top products, quality indicators |
| `screenshots/definitions.png` | Rejection codes and the metric definitions with the timezone note |

## The project page

`docs/index.html` is generated, and `docs/demo/datapulse/` holds copies of
`__init__.py`, `validate.py`, `reference.py` and `preview.py` taken from
`src/datapulse` at build time, so the browser demo always runs the current code:

```bash
datapulse report --from 2026-01-05 --to 2026-01-11 --format json --export /tmp/report.json
python scripts/build_pages.py /tmp/report.json docs/index.html
```

The page itself is plain HTML, CSS and one script; the sample file it offers is
`docs/demo/sample_sales.csv`, generated with
`datapulse generate --seed 7 --lines 120 --invalid 4 --duplicates 3`.
