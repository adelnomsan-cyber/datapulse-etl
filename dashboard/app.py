"""DataPulse dashboard (DP-05).

Read-only by construction: it connects with ``DATAPULSE_REPORT_URL``, a role
that holds ``SELECT`` on the report views and ``EXECUTE`` on the report
functions only. Nothing in this file issues a write statement.

Run with::

    streamlit run dashboard/app.py
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from sqlalchemy import Engine, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from datapulse import reports  # noqa: E402
from datapulse.config import ConfigError, Settings, load_settings  # noqa: E402
from datapulse.db import report_engine  # noqa: E402

st.set_page_config(page_title="DataPulse", page_icon="📊", layout="wide")


@st.cache_resource(show_spinner=False)
def get_engine(report_url: str) -> Engine:
    return report_engine(Settings(importer_url=report_url, report_url=report_url))


def settings() -> Settings | None:
    try:
        return load_settings(require_report=True)
    except ConfigError as exc:
        st.error(f"Configuration problem: {exc}")
        st.stop()
    return None


@st.cache_data(ttl=60, show_spinner=False)
def available_range(report_url: str) -> tuple[date, date] | None:
    engine = get_engine(report_url)
    with engine.connect() as conn:
        row = conn.execute(
            text("SELECT min(sales_date), max(sales_date) FROM v_daily_revenue")
        ).one()
    if row[0] is None:
        return None
    return row[0], row[1]


@st.cache_data(ttl=60, show_spinner=False)
def load_report(
    report_url: str, date_from: date, date_to: date, store: str | None
) -> dict[str, object]:
    return reports.build_report(get_engine(report_url), date_from, date_to, store=store, top=5)


@st.cache_data(ttl=60, show_spinner=False)
def load_quality(report_url: str) -> dict[str, object]:
    return reports.quality(get_engine(report_url))


@st.cache_data(ttl=60, show_spinner=False)
def load_last_import(report_url: str) -> dict[str, object] | None:
    return reports.last_successful_import(get_engine(report_url))


def _numeric(frame: pd.DataFrame, columns: tuple[str, ...]) -> pd.DataFrame:
    """Decimal values arrive as strings; charts need numbers."""
    for column in columns:
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce").fillna(0)
    return frame


def main() -> None:
    config = settings()
    if config is None or config.report_url is None:
        return
    report_url = config.report_url
    display_tz = ZoneInfo(config.report_timezone)

    st.title("DataPulse")
    st.caption(
        "Retail sales quality and revenue dashboard. Read-only: the dashboard role cannot "
        "insert, update or delete."
    )

    last_import = load_last_import(report_url)
    bounds = available_range(report_url)

    if bounds is None:
        st.info(
            "No imported data yet. Generate a fixture and import it:\n\n"
            "```\ndatapulse generate --seed 42\ndatapulse import fixtures/sample_sales.csv\n```"
        )
        st.subheader("Data quality")
        st.write("No import runs recorded.")
        _definitions(config)
        return

    min_day, max_day = bounds
    default_from = max(min_day, max_day - timedelta(days=6))

    with st.sidebar:
        st.header("Filters")
        selected = st.date_input(
            "Date range (UTC dates)",
            value=(default_from, max_day),
            min_value=min_day,
            max_value=max_day,
        )
        if isinstance(selected, tuple):
            date_from, date_to = selected[0], selected[-1]
        else:
            date_from = date_to = selected
        stores = reports.store_daily(get_engine(report_url), date_from, date_to)
        store_options = ["All stores"] + sorted({row["store_external_id"] for row in stores})
        store_choice = st.selectbox("Store", store_options)
        store = None if store_choice == "All stores" else store_choice
        st.caption(f"Displayed times in {config.report_timezone}; dates are UTC.")

    report = load_report(report_url, date_from, date_to, store)
    daily = _numeric(
        pd.DataFrame(report["daily"]), ("net_revenue", "transaction_count", "line_count")
    )
    categories = _numeric(
        pd.DataFrame(report["categories"]), ("net_revenue", "quantity", "line_count")
    )
    top_products = _numeric(pd.DataFrame(report["top_products"]), ("net_revenue", "quantity"))
    quality = report["quality"]

    revenue = float(daily["net_revenue"].sum()) if not daily.empty else 0.0
    transactions = int(daily["transaction_count"].sum()) if not daily.empty else 0
    lines = int(daily["line_count"].sum()) if not daily.empty else 0

    left, middle, right, far = st.columns(4)
    left.metric("Net revenue (EUR)", f"{revenue:,.2f}")
    middle.metric("Transactions", f"{transactions:,}")
    right.metric("Sales lines", f"{lines:,}")
    far.metric("Rejected rows (all runs)", f"{quality.get('total_rejected', 0):,}")

    if last_import is None:
        st.warning("No successful import recorded yet.")
    else:
        finished = last_import.get("finished_at")
        when = pd.Timestamp(finished).tz_convert(display_tz) if finished else "unknown"
        st.caption(
            f"Last successful import: {when} ({config.report_timezone}) · "
            f"file {last_import.get('file_name')} · accepted {last_import.get('accepted_count')} · "
            f"duplicates {last_import.get('duplicate_count')} · "
            f"rejected {last_import.get('rejected_count')}"
        )

    st.subheader("Net revenue per day (UTC)")
    if daily.empty or daily["net_revenue"].sum() == 0:
        st.info("No sales in the selected range. Widen the date range or import a file.")
    else:
        chart = daily.set_index("sales_date")[["net_revenue"]]
        st.line_chart(chart, height=280)
        st.dataframe(daily, hide_index=True)

    left_col, right_col = st.columns(2)
    with left_col:
        st.subheader("Category trend")
        if categories.empty or categories["net_revenue"].sum() == 0:
            st.info("No category data in the selected range.")
        else:
            pivot = categories.pivot_table(
                index="sales_date", columns="category", values="net_revenue", aggfunc="sum"
            ).fillna(0)
            st.bar_chart(pivot, height=280)
    with right_col:
        st.subheader("Top products")
        if top_products.empty:
            st.info("No product data in the selected range.")
        else:
            st.bar_chart(
                top_products.set_index("name")[["net_revenue"]], height=280, horizontal=True
            )
            st.dataframe(top_products, hide_index=True)

    st.subheader("Data quality")
    quality_cols = st.columns(4)
    quality_cols[0].metric("Import runs", f"{quality.get('total_runs', 0):,}")
    quality_cols[1].metric("Completed", f"{quality.get('completed_runs', 0):,}")
    quality_cols[2].metric("Failed", f"{quality.get('failed_runs', 0):,}")
    quality_cols[3].metric("Rejection rate", f"{quality.get('rejection_rate', 0)}%")

    rejections = pd.DataFrame(report["rejections"])
    if rejections.empty:
        st.write("No rejected rows recorded.")
    else:
        st.dataframe(rejections, hide_index=True)

    _definitions(config)


def _definitions(config: Settings) -> None:
    st.divider()
    st.subheader("Definitions")
    st.markdown(
        """
- **Line net** = `quantity × unit_price − discount`, calculated per line in `NUMERIC`.
- **Net revenue** = sum of line net over the selected range.
- **Transaction count** = `count(distinct transaction_id)` (a transaction may have several lines).
- **Dates** are aggregated by **UTC date**; `sold_at` is converted to UTC at import time.
- **Excluded from the MVP:** VAT, refunds, returns, multi-currency.
- **Duplicates** are identical business keys with an identical payload; conflicting
  payloads are quarantined in `rejections`, never silently overwritten.
        """
    )
    st.caption(f"Aggregation timezone: UTC · dashboard display timezone: {config.report_timezone}")


main()
