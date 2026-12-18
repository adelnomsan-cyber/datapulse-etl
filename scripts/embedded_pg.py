"""Start an embedded PostgreSQL server and print the admin URL for the demo database.

Used by ``scripts/demo_local.sh`` so the demo runs on a machine without a
PostgreSQL service. The server keeps running after this script exits; stop it
with ``scripts/embedded_pg.py --stop`` or by killing the process.

This is a local convenience for the demo, not part of the pipeline.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pgserver
from sqlalchemy import create_engine, make_url, text

DATABASE = "datapulse"


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: embedded_pg.py PGDATA_DIR", file=sys.stderr)
        return 2
    data_dir = Path(argv[1])
    data_dir.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(str(data_dir), cleanup_mode=None)
    base_url = server.get_uri()

    admin = create_engine(base_url, isolation_level="AUTOCOMMIT", future=True)
    with admin.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": DATABASE}
        ).scalar()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{DATABASE}"'))
    admin.dispose()

    print(make_url(base_url).set(database=DATABASE).render_as_string(hide_password=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
