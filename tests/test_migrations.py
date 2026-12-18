"""Migration smoke test: upgrade on an empty database, then downgrade."""

from __future__ import annotations

import uuid

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text

from tests.conftest import REPO_ROOT, DatabaseFixture


def alembic_config(url: str) -> Config:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    config.attributes["db_url"] = url
    return config


@pytest.fixture()
def scratch_database(test_database: DatabaseFixture):
    name = f"dp_mig_{uuid.uuid4().hex[:8]}"
    base = create_engine(test_database.admin_url, isolation_level="AUTOCOMMIT", future=True)
    with base.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(test_database.admin_url).set(database=name)
    try:
        yield url.render_as_string(hide_password=False), name, base
    finally:
        base.dispose()


def _objects(url: str) -> dict[str, set[str]]:
    engine = create_engine(url, future=True)
    try:
        with engine.connect() as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public'"
                    )
                )
            }
            views = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT table_name FROM information_schema.views "
                        "WHERE table_schema = 'public'"
                    )
                )
            }
            functions = {
                row[0]
                for row in conn.execute(
                    text(
                        "SELECT routine_name FROM information_schema.routines "
                        "WHERE routine_schema = 'public'"
                    )
                )
            }
    finally:
        engine.dispose()
    return {"tables": tables, "views": views, "functions": functions}


def test_upgrade_then_downgrade(scratch_database) -> None:
    url, name, base = scratch_database
    config = alembic_config(url)

    command.upgrade(config, "head")
    objects = _objects(url)
    assert {
        "stores",
        "products",
        "import_runs",
        "sales_lines",
        "rejections",
        "staging_sales",
    } <= objects["tables"]
    assert {
        "v_daily_revenue",
        "v_daily_store_revenue",
        "v_category_daily",
        "v_product_daily",
        "v_import_quality",
    } <= objects["views"]
    assert {"dp_report_totals", "dp_report_stores", "dp_report_quality"} <= objects["functions"]

    engine = create_engine(url, future=True)
    try:
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM stores")).scalar() == 5
            assert conn.execute(text("SELECT count(*) FROM products")).scalar() == 20
    finally:
        engine.dispose()

    command.downgrade(config, "base")
    remaining = _objects(url)
    assert remaining["tables"] <= {"alembic_version"}
    assert remaining["views"] == set()
    assert remaining["functions"] == set()

    with base.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
