"""Engine helpers.

Two connection URLs exist by design:

* ``importer_url``  - role with INSERT/UPDATE/DELETE on the pipeline tables.
* ``report_url``    - role with SELECT on report views only (dashboard, reports).

Nothing in the codebase silently falls back from one to the other.
"""

from __future__ import annotations

from sqlalchemy import Engine, create_engine, make_url

from datapulse.config import ConfigError, Settings


def mask_url(url: str) -> str:
    """Render a connection URL with the password removed, for logs and errors."""
    parsed = make_url(url)
    return parsed.set(password="***").render_as_string(hide_password=True)  # noqa: S106


def make_engine(url: str, *, pool_size: int = 5) -> Engine:
    if not url:
        raise ConfigError("database URL is empty")
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=2,
        future=True,
        connect_args={"application_name": "datapulse"},
    )


def importer_engine(settings: Settings) -> Engine:
    if not settings.importer_url:
        raise ConfigError("DATAPULSE_IMPORTER_URL is not set (see .env.example)")
    return make_engine(settings.importer_url)


def report_engine(settings: Settings) -> Engine:
    if not settings.report_url:
        raise ConfigError("DATAPULSE_REPORT_URL is not set; the dashboard is read-only by design")
    return make_engine(settings.report_url, pool_size=2)
