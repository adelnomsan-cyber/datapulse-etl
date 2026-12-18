"""Test fixtures.

The suite needs a real PostgreSQL server because the acceptance criteria are
about transactional behaviour, ``NUMERIC`` arithmetic, UTC date boundaries and
role privileges - none of which SQLite can prove.

Database selection, in order:

1. ``DATAPULSE_TEST_DATABASE_URL`` (used by CI: the postgres service container).
2. An embedded server started through the optional ``pgserver`` package, for a
   developer machine without PostgreSQL installed.

Either way a throw-away database is created for the session, migrations are
applied, and the two least-privilege roles are created.
"""

from __future__ import annotations

import os
import tempfile
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, make_url, text

from datapulse.config import Settings
from datapulse.roles import apply_roles

REPO_ROOT = Path(__file__).resolve().parents[1]
IMPORTER_ROLE = "dp_test_importer"
DASHBOARD_ROLE = "dp_test_dashboard"
ROLE_PASSWORD = "test-role-password"


@dataclass(frozen=True, slots=True)
class DatabaseFixture:
    admin_url: str
    importer_url: str
    report_url: str
    name: str

    def admin_engine(self) -> Engine:
        return create_engine(self.admin_url, future=True)


def _embedded_admin_url() -> str:
    try:
        import pgserver
    except ImportError:  # pragma: no cover - depends on the environment
        pytest.exit(
            "No database for the test suite. Set DATAPULSE_TEST_DATABASE_URL to a "
            "PostgreSQL URL, or install the optional dependency 'pgserver'.",
            returncode=2,
        )
    data_dir = Path(tempfile.mkdtemp(prefix="datapulse-pgdata-"))
    server = pgserver.get_server(str(data_dir), cleanup_mode="stop")
    return server.get_uri()


def _run_migrations(url: str) -> None:
    config = Config(str(REPO_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(REPO_ROOT / "migrations"))
    config.attributes["db_url"] = url
    command.upgrade(config, "head")


@pytest.fixture(scope="session")
def test_database() -> Iterator[DatabaseFixture]:
    base_url = os.environ.get("DATAPULSE_TEST_DATABASE_URL", "").strip()
    if not base_url:
        base_url = _embedded_admin_url()

    database_name = f"dp_test_{uuid.uuid4().hex[:10]}"
    admin_base = create_engine(base_url, isolation_level="AUTOCOMMIT", future=True)
    try:
        with admin_base.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{database_name}"'))
    finally:
        admin_base.dispose()

    database_url = make_url(base_url).set(database=database_name)
    admin_url = database_url.render_as_string(hide_password=False)
    _run_migrations(admin_url)

    admin = create_engine(admin_url, future=True)
    try:
        apply_roles(
            admin,
            importer_password=ROLE_PASSWORD,
            dashboard_password=ROLE_PASSWORD,
            importer_role=IMPORTER_ROLE,
            dashboard_role=DASHBOARD_ROLE,
        )
    finally:
        admin.dispose()

    yield DatabaseFixture(
        admin_url=admin_url,
        importer_url=database_url.set(
            username=IMPORTER_ROLE, password=ROLE_PASSWORD
        ).render_as_string(hide_password=False),
        report_url=database_url.set(
            username=DASHBOARD_ROLE, password=ROLE_PASSWORD
        ).render_as_string(hide_password=False),
        name=database_name,
    )

    cleanup = create_engine(base_url, isolation_level="AUTOCOMMIT", future=True)
    try:
        with cleanup.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{database_name}" WITH (FORCE)'))
    except Exception:  # pragma: no cover - best effort cleanup  # noqa: S110
        pass
    finally:
        cleanup.dispose()


@pytest.fixture(scope="session")
def admin_engine(test_database: DatabaseFixture) -> Iterator[Engine]:
    engine = test_database.admin_engine()
    yield engine
    engine.dispose()


@pytest.fixture(autouse=True)
def clean_tables(admin_engine: Engine) -> Iterator[None]:
    with admin_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE sales_lines, rejections, staging_sales, import_runs "
                "RESTART IDENTITY CASCADE"
            )
        )
    yield


@pytest.fixture()
def settings(test_database: DatabaseFixture) -> Settings:
    """Settings with a deliberately small chunk size to exercise chunking."""
    return Settings(
        importer_url=test_database.importer_url,
        report_url=test_database.report_url,
        chunk_size=25,
        max_parse_errors=1_000,
        max_column_length=80,
    )


@pytest.fixture()
def importer_engine(test_database: DatabaseFixture) -> Iterator[Engine]:
    engine = create_engine(test_database.importer_url, future=True)
    yield engine
    engine.dispose()


@pytest.fixture()
def report_engine_fixture(test_database: DatabaseFixture) -> Iterator[Engine]:
    engine = create_engine(test_database.report_url, future=True)
    yield engine
    engine.dispose()
