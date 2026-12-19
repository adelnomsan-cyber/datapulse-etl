"""Environment-driven configuration.

Every limit that protects the importer is configurable so that the caps can be
tightened per deployment without a code change. Defaults are documented in
``.env.example`` and in ``docs/threat-model.md``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace

DEFAULT_CHUNK_SIZE = 20_000


class ConfigError(RuntimeError):
    """Raised when required configuration is missing or invalid."""


def _int_env(name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer, got {raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {value}")
    return value


@dataclass(frozen=True, slots=True)
class Settings:
    """Resolved runtime settings for one CLI or dashboard process."""

    importer_url: str | None = None
    report_url: str | None = None
    chunk_size: int = DEFAULT_CHUNK_SIZE
    max_file_bytes: int = 50 * 1024 * 1024
    max_rows: int = 500_000
    max_parse_errors: int = 1_000
    max_column_length: int = 80
    report_timezone: str = "UTC"
    fault_inject: str | None = None

    def with_chunk_size(self, chunk_size: int | None) -> Settings:
        """Return a copy with an explicit chunk size (CLI override)."""
        if chunk_size is None:
            return self
        if chunk_size < 1:
            raise ConfigError("chunk size must be >= 1")
        return replace(self, chunk_size=chunk_size)


def load_settings(*, require_report: bool = False, require_database: bool = True) -> Settings:
    """Read settings from the environment.

    ``require_report`` is used by the dashboard and by ``datapulse report``,
    which must never fall back to the read/write importer role.
    ``require_database=False`` is used by ``datapulse check``, which is a dry
    run: it needs the limits but no connection, so it works before a database
    exists.
    """
    importer_url = os.environ.get("DATAPULSE_IMPORTER_URL", "").strip() or None
    if importer_url is None and not require_report and require_database:
        raise ConfigError("DATAPULSE_IMPORTER_URL is not set (see .env.example)")
    report_url = os.environ.get("DATAPULSE_REPORT_URL", "").strip() or None
    if require_report and report_url is None:
        raise ConfigError("DATAPULSE_REPORT_URL is not set (see .env.example)")
    return Settings(
        importer_url=importer_url,
        report_url=report_url,
        chunk_size=_int_env("DATAPULSE_CHUNK_SIZE", DEFAULT_CHUNK_SIZE),
        max_file_bytes=_int_env("DATAPULSE_MAX_FILE_BYTES", 50 * 1024 * 1024, minimum=1024),
        max_rows=_int_env("DATAPULSE_MAX_ROWS", 500_000),
        max_parse_errors=_int_env("DATAPULSE_MAX_PARSE_ERRORS", 1_000, minimum=0),
        max_column_length=_int_env("DATAPULSE_MAX_COLUMN_LENGTH", 80, minimum=8),
        report_timezone=os.environ.get("DATAPULSE_REPORT_TIMEZONE", "UTC").strip() or "UTC",
        fault_inject=os.environ.get("DATAPULSE_FAULT_INJECT", "").strip() or None,
    )
