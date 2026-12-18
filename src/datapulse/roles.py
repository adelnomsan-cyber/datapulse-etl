"""Database roles for least privilege.

Two roles are created:

* ``datapulse_importer``  - read/write on the pipeline tables (no DDL).
* ``datapulse_dashboard`` - ``SELECT`` on the report views and ``EXECUTE`` on the
  report functions, nothing else. Acceptance test DP-A5 proves that this role
  cannot write.

Role names are validated and composed with psycopg's ``sql`` module, so no
user input is ever concatenated into DDL.
"""

from __future__ import annotations

import re

from psycopg import sql
from sqlalchemy import Engine

ROLE_NAME_RE = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")

PIPELINE_TABLES = (
    "stores",
    "products",
    "import_runs",
    "sales_lines",
    "rejections",
    "staging_sales",
)

REPORT_VIEWS = (
    "v_daily_revenue",
    "v_daily_store_revenue",
    "v_category_daily",
    "v_product_daily",
    "v_import_quality",
)

DEFAULT_IMPORTER_ROLE = "datapulse_importer"
DEFAULT_DASHBOARD_ROLE = "datapulse_dashboard"


def _identifier(name: str) -> sql.Identifier:
    if not ROLE_NAME_RE.match(name):
        raise ValueError(f"invalid role name {name!r}")
    return sql.Identifier(name)


def _join_identifiers(names: tuple[str, ...]) -> sql.Composable:
    return sql.SQL(", ").join(_identifier(name) for name in names)


def apply_roles(
    engine: Engine,
    *,
    importer_password: str,
    dashboard_password: str,
    importer_role: str = DEFAULT_IMPORTER_ROLE,
    dashboard_role: str = DEFAULT_DASHBOARD_ROLE,
) -> dict[str, str]:
    """Create/refresh both roles and their grants. Idempotent."""
    if importer_role == dashboard_role:
        raise ValueError("importer and dashboard roles must differ")
    statements: list[sql.Composable] = []

    credentials = ((importer_role, importer_password), (dashboard_role, dashboard_password))
    for role, password in credentials:
        statements.append(
            sql.SQL(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {}) "
                "THEN CREATE ROLE {} LOGIN; END IF; END $$;"
            ).format(sql.Literal(role), _identifier(role))
        )
        statements.append(
            sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                _identifier(role), sql.Literal(password)
            )
        )

    statements.append(
        sql.SQL("GRANT USAGE ON SCHEMA public TO {}, {}").format(
            _identifier(importer_role), _identifier(dashboard_role)
        )
    )
    statements.append(
        sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON {} TO {}").format(
            _join_identifiers(PIPELINE_TABLES), _identifier(importer_role)
        )
    )
    statements.append(
        sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(
            _identifier(importer_role)
        )
    )
    statements.append(
        sql.SQL("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {}").format(
            _identifier(dashboard_role)
        )
    )
    statements.append(
        sql.SQL("GRANT SELECT ON {} TO {}").format(
            _join_identifiers(REPORT_VIEWS), _identifier(dashboard_role)
        )
    )
    statements.append(
        sql.SQL("GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO {}").format(
            _identifier(dashboard_role)
        )
    )
    for role in (importer_role, dashboard_role):
        statements.append(
            sql.SQL("REVOKE CREATE ON SCHEMA public FROM {}").format(_identifier(role))
        )

    raw = engine.raw_connection()
    try:
        with raw.cursor() as cursor:
            for statement in statements:
                cursor.execute(statement)
        raw.commit()
    finally:
        raw.close()

    return {"importer_role": importer_role, "dashboard_role": dashboard_role}
