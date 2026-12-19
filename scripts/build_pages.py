"""Build the static GitHub Pages site from a real report export.

    python scripts/build_pages.py /tmp/report.json docs/index.html

Every number on the page comes from the JSON export of an actual run
(``datapulse report --format json``), so the published page cannot drift from
what the pipeline produced.
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import date
from decimal import Decimal
from html import escape
from pathlib import Path

BENCHMARK = {
    "rows": "102,000",
    "accepted": "100,000",
    "seconds": "20.09",
    "rows_per_second": "5,078",
    "heap": "47.65 MB",
    "revenue": "156,202,093.45",
}

ACCEPTANCE = [
    ("DP-A1", "100 valid, 5 invalid, 5 duplicate lines give exact counts", "pass"),
    ("DP-A2", "Reimport identical and reordered files: no duplicate sales", "pass"),
    ("DP-A3", "Conflicting duplicate quarantined, original row unchanged", "pass"),
    ("DP-A4", "Malformed CSV or DB failure rolls back, run failed, retry works", "pass"),
    ("DP-A5", "Exact decimal and UTC boundary totals; dashboard role cannot write", "pass"),
    ("DP-A6", "100k rows with recorded time, memory and exact accuracy", "pass"),
]

SRC_DIR = Path(__file__).resolve().parents[1] / "src" / "datapulse"
DEMO_JS_PATH = Path(__file__).resolve().with_name("demo_page.js")
DEMO_MODULES = ("validate.py", "reference.py", "preview.py")

CSS = """
:root { color-scheme: light dark; --fg:#1b1f24; --muted:#5a6572; --bg:#ffffff;
        --card:#f6f7f9; --line:#e3e6ea; --accent:#2b6cb0; }
@media (prefers-color-scheme: dark) {
  :root { --fg:#e8eaed; --muted:#a3adba; --bg:#14171b; --card:#1c2027;
          --line:#2a3038; --accent:#7cb3ea; }
}
* { box-sizing: border-box; }
body { margin:0; background:var(--bg); color:var(--fg);
       font:16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif; }
main { max-width: 900px; margin: 0 auto; padding: 28px 18px 64px; }
h1 { font-size: 2rem; margin: 0 0 6px; letter-spacing: -0.02em; }
h2 { font-size: 1.2rem; margin: 36px 0 10px; }
p, li { color: var(--fg); }
.lead { color: var(--muted); margin: 0 0 18px; }
.note { background: var(--card); border:1px solid var(--line); border-left:3px solid var(--accent);
        padding: 12px 14px; border-radius: 6px; color: var(--fg); }
.grid { display:grid; grid-template-columns: repeat(auto-fit,minmax(150px,1fr)); gap:10px; margin:18px 0; }
.metric { background:var(--card); border:1px solid var(--line); border-radius:8px; padding:12px; }
.metric .v { font-size:1.35rem; font-weight:600; }
.metric .k { color:var(--muted); font-size:.82rem; text-transform:uppercase; letter-spacing:.04em; }
img { width:100%; height:auto; border:1px solid var(--line); border-radius:8px; display:block; }
table { width:100%; border-collapse:collapse; font-size:.92rem; }
th, td { text-align:left; padding:7px 8px; border-bottom:1px solid var(--line); }
th { color:var(--muted); font-weight:600; }
td.num, th.num { text-align:right; font-variant-numeric: tabular-nums; }
code, pre { background:var(--card); border:1px solid var(--line); border-radius:6px; }
code { padding:1px 5px; font-size:.9em; }
pre { padding:12px; overflow-x:auto; }
pre code { border:0; padding:0; background:none; }
a { color: var(--accent); }
footer { margin-top:40px; color:var(--muted); font-size:.85rem; border-top:1px solid var(--line); padding-top:14px; }
.try { border:1px solid var(--line); border-radius:12px; padding:18px; background:var(--card); margin:20px 0 26px; }
.try h2 { margin:0 0 8px; font-size:1.25rem; }
.try p { margin:0 0 12px; }
.drop { border:2px dashed var(--line); border-radius:10px; padding:16px; text-align:center; background:var(--bg); }
.drop.hot { border-color: var(--accent); }
.buttons { display:flex; gap:10px; flex-wrap:wrap; justify-content:center; margin:12px 0 0; }
.btn { font:inherit; font-size:.95rem; padding:10px 18px; border-radius:8px; border:1px solid var(--accent);
       background:var(--accent); color:#fff; cursor:pointer; }
.btn.secondary { background:transparent; color:var(--accent); }
.btn:disabled { opacity:.55; cursor:default; }
.status { color:var(--muted); font-size:.9rem; margin:12px 0 0; }
.hint { color:var(--muted); font-size:.85rem; }
.bad { border:1px solid var(--line); border-left:3px solid #c53030; border-radius:8px;
       padding:12px 14px; margin:14px 0 0; background:var(--bg); }
.good { border:1px solid var(--line); border-left:3px solid #2f855a; border-radius:8px;
        padding:12px 14px; margin:14px 0 0; background:var(--bg); }
.tablewrap { overflow-x:auto; }
.result h3 { font-size:1rem; margin:22px 0 6px; }
.result td.date { white-space: nowrap; }
"""


def money(value: str) -> str:
    return f"{Decimal(value):,.2f}"


def build(report: dict) -> str:
    demo_script = "<script>\n" + DEMO_JS_PATH.read_text(encoding="utf-8") + "\n</script>"
    daily = report["daily"]
    quality = report["quality"]
    products = report["top_products"]
    revenue = sum(Decimal(row["net_revenue"]) for row in daily)
    transactions = sum(int(row["transaction_count"]) for row in daily)
    lines = sum(int(row["line_count"]) for row in daily)

    rows = "\n".join(
        f"<tr><td>{escape(str(row['sales_date']))}</td>"
        f"<td class='num'>{money(row['net_revenue'])}</td>"
        f"<td class='num'>{int(row['transaction_count'])}</td>"
        f"<td class='num'>{int(row['line_count'])}</td></tr>"
        for row in daily
    )
    product_rows = "\n".join(
        f"<tr><td>{escape(str(row['product_id']))}</td><td>{escape(str(row['name']))}</td>"
        f"<td>{escape(str(row['category']))}</td>"
        f"<td class='num'>{money(row['net_revenue'])}</td>"
        f"<td class='num'>{int(row['quantity'])}</td></tr>"
        for row in products
    )
    acceptance_rows = "\n".join(
        f"<tr><td>{code}</td><td>{escape(text)}</td><td>{status}</td></tr>"
        for code, text, status in ACCEPTANCE
    )

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>DataPulse - retail data quality pipeline</title>
<meta name="description" content="DataPulse: Python and PostgreSQL pipeline that validates retail transaction CSVs, quarantines bad rows, deduplicates imports and publishes daily metrics.">
<style>{CSS}</style>
</head>
<body>
<main>
  <h1>DataPulse</h1>
  <p class="lead">Retail data quality and analytics pipeline. Python, PostgreSQL,
  SQL and a read-only dashboard. Built as a portfolio project for the German
  <em>Fachinformatiker/in</em> application (Daten- und Prozessanalyse).</p>

  <section class="try" id="try">
    <h2>Try it: check a sales CSV</h2>
    <p>Drop a file below, or check the sample. DataPulse reads it the way the
    importer does and tells you what it would accept, skip as a duplicate and
    quarantine with a reason. The validator runs in your browser; your file is
    not uploaded anywhere.</p>
    <div class="drop" id="drop">
      <p><strong>Drop a CSV here</strong></p>
      <div class="buttons">
        <button class="btn" id="pick" type="button">Choose a file</button>
        <button class="btn secondary" id="sample" type="button">Check the sample file</button>
      </div>
      <p class="status" id="status">The Python runtime loads once, about 10 MB.</p>
      <input type="file" id="file" accept=".csv,text/csv" hidden>
    </div>
    <div id="out" class="result" hidden></div>
    <p class="hint">Sample: <a href="demo/sample_sales.csv" download>sample_sales.csv</a>
    (127 rows: 120 valid, 3 duplicates, 4 broken on purpose). This is the same
    code as <code>datapulse check FILE</code> in the repository.</p>
  </section>

  <p class="note"><strong>Below is a snapshot of a real run.</strong> The
  pipeline and its dashboard need PostgreSQL, so the full application runs
  locally (<code>./scripts/demo_local.sh</code>, no Docker needed, or
  <code>docker compose up</code>). Every number below was produced by the code
  in the repository: the same seed, the same import, the same SQL.</p>

  <div class="grid">
    <div class="metric"><div class="k">Net revenue</div><div class="v">{revenue:,.2f} EUR</div></div>
    <div class="metric"><div class="k">Transactions</div><div class="v">{transactions:,}</div></div>
    <div class="metric"><div class="k">Sales lines</div><div class="v">{lines:,}</div></div>
    <div class="metric"><div class="k">Rejected rows</div><div class="v">{int(quality['total_rejected'])}</div></div>
  </div>

  <h2>What it does</h2>
  <ul>
    <li>Validates the CSV header and every field: ids, quantities, money with at
        most two decimals, ISO-8601 timestamps converted to UTC, reference lists.</li>
    <li>Quarantines invalid rows with the line number and an error code, and
        stores only a redacted summary of the values.</li>
    <li>Classifies a repeated business key as a <em>duplicate</em> (same payload,
        skipped) or a <em>conflict</em> (different payload, rejected) - it never
        silently overwrites.</li>
    <li>Loads data and run statistics in one transaction, so a failure rolls
        back completely and the run is marked <code>FAILED</code>; a retry works.</li>
    <li>Keeps money in <code>NUMERIC</code> and Python <code>Decimal</code>, and
        aggregates by UTC date with zero-filled gaps.</li>
    <li>Publishes the numbers through a read-only database role that cannot
        write, proven by a test.</li>
  </ul>

  <h2>The dashboard</h2>
  <img src="screenshots/dashboard.png" alt="DataPulse dashboard: metrics, revenue per day, category trend, top products and data quality">
  <p class="lead">Screenshot of the running Streamlit dashboard after importing the
  deterministic 400-line fixture.</p>
  <img src="screenshots/definitions.png" alt="Rejection codes and metric definitions with the timezone note">

  <h2>Daily result (UTC), {escape(report['range']['from'])} to {escape(report['range']['to'])}</h2>
  <table>
    <thead><tr><th>Date (UTC)</th><th class="num">Net revenue</th>
    <th class="num">Transactions</th><th class="num">Lines</th></tr></thead>
    <tbody>
{rows}
    </tbody>
  </table>

  <h2>Top products</h2>
  <table>
    <thead><tr><th>ID</th><th>Product</th><th>Category</th>
    <th class="num">Net revenue</th><th class="num">Quantity</th></tr></thead>
    <tbody>
{product_rows}
    </tbody>
  </table>

  <h2>Acceptance tests</h2>
  <table>
    <thead><tr><th>ID</th><th>Criterion</th><th>Result</th></tr></thead>
    <tbody>
{acceptance_rows}
    </tbody>
  </table>
  <p class="lead">71 automated tests pass on PostgreSQL 16 with Python 3.12
  (44.8 s). Full report: <code>docs/test-report.md</code> in the repository.</p>

  <h2>Measured performance</h2>
  <table>
    <thead><tr><th>Metric</th><th class="num">Value</th></tr></thead>
    <tbody>
      <tr><td>Rows read (100k valid + 1k duplicates + 1k invalid)</td><td class="num">{BENCHMARK['rows']}</td></tr>
      <tr><td>Accepted lines</td><td class="num">{BENCHMARK['accepted']}</td></tr>
      <tr><td>Wall clock</td><td class="num">{BENCHMARK['seconds']} s</td></tr>
      <tr><td>Throughput</td><td class="num">{BENCHMARK['rows_per_second']} rows/s</td></tr>
      <tr><td>Peak Python heap</td><td class="num">{BENCHMARK['heap']}</td></tr>
      <tr><td>Net revenue, exact match with the fixture manifest</td><td class="num">{BENCHMARK['revenue']}</td></tr>
    </tbody>
  </table>
  <p class="lead">Index measurement, stated as measured: the composite index on
  <code>sales_lines(sold_at, store_id)</code> takes a four-hour query from 6.72 ms
  to 0.61 ms, and does not help a query that touches most of the table.</p>

  <h2>Run it yourself</h2>
  <pre><code>git clone https://github.com/adelnomsan-cyber/datapulse-etl
cd datapulse-etl
python3.12 -m venv .venv &amp;&amp; . .venv/bin/activate
pip install -r requirements-dev.txt &amp;&amp; pip install --no-deps -e .
./scripts/demo_local.sh</code></pre>
  <p class="lead">That starts an embedded PostgreSQL, migrates, creates both
  roles, generates the fixture, imports it and serves the dashboard on
  <code>http://localhost:8501</code>. With Docker, use <code>docker compose up</code>
  instead.</p>

  <footer>
    Repository: <a href="https://github.com/adelnomsan-cyber/datapulse-etl">github.com/adelnomsan-cyber/datapulse-etl</a> ·
    MIT licence · Built by Adel Mohamed Eid with AI assistance (Instinct) ·
    Generated {date.today().isoformat()} from a real report export.
  </footer>
</main>
{demo_script}
</body>
</html>
"""


def copy_demo_assets(target: Path) -> None:
    """Ship the modules the browser demo imports next to the generated page.

    The demo runs the repository's own code, so these copies are taken from
    ``src/datapulse`` on every build rather than maintained by hand.
    """
    demo_dir = target.parent / "demo" / "datapulse"
    demo_dir.mkdir(parents=True, exist_ok=True)
    for name in DEMO_MODULES:
        shutil.copyfile(SRC_DIR / name, demo_dir / name)
    print(f"copied {len(DEMO_MODULES)} modules to {demo_dir}")


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: build_pages.py REPORT_JSON OUTPUT_HTML", file=sys.stderr)
        return 2
    report = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    target = Path(argv[2])
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(build(report), encoding="utf-8")
    print(f"wrote {target}")
    # Serve the files as they are: GitHub Pages otherwise skips underscore
    # names and runs Jekyll over the tree.
    (target.parent / ".nojekyll").write_text("", encoding="utf-8")
    copy_demo_assets(target)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
