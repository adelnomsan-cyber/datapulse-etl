#!/usr/bin/env bash
# One-command local demo (no Docker required).
#
#   ./scripts/demo_local.sh
#
# Starts an embedded PostgreSQL, applies the migrations, creates the importer
# and read-only dashboard roles, generates a deterministic fixture, imports it
# and serves the dashboard on http://localhost:8501.
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON=${PYTHON:-python}
PGDATA=${DATAPULSE_PGDATA:-$PWD/.pgdata}
export DATAPULSE_ADMIN_URL=$("$PYTHON" scripts/embedded_pg.py "$PGDATA" | tail -1)
export DATAPULSE_IMPORTER_PASSWORD=${DATAPULSE_IMPORTER_PASSWORD:-demo-importer-password}
export DATAPULSE_DASHBOARD_PASSWORD=${DATAPULSE_DASHBOARD_PASSWORD:-demo-dashboard-password}

echo "admin: $DATAPULSE_ADMIN_URL"
"$PYTHON" -m datapulse db upgrade
"$PYTHON" -m datapulse db roles

export DATAPULSE_IMPORTER_URL=$("$PYTHON" scripts/url_for.py "$DATAPULSE_ADMIN_URL" \
  datapulse_importer "$DATAPULSE_IMPORTER_PASSWORD")
export DATAPULSE_REPORT_URL=$("$PYTHON" scripts/url_for.py "$DATAPULSE_ADMIN_URL" \
  datapulse_dashboard "$DATAPULSE_DASHBOARD_PASSWORD")

"$PYTHON" -m datapulse generate --seed 42 --lines 400 --invalid 8 --duplicates 6 \
  --out fixtures/generated/sample_sales.csv
"$PYTHON" -m datapulse import fixtures/generated/sample_sales.csv || true
"$PYTHON" -m datapulse report --from 2026-01-05 --to 2026-01-11

echo "starting dashboard on http://localhost:8501"
exec "$PYTHON" -m streamlit run dashboard/app.py --server.port 8501 --server.headless true
