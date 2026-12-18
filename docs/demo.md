# Demo

Two ways to run the same thing: Compose (if you have Docker) or a local virtual
environment with an embedded PostgreSQL (no Docker needed).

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
