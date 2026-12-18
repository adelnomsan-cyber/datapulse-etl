"""Print a connection URL for another role, e.g. ``url_for.py URL user password``."""

from __future__ import annotations

import sys

from sqlalchemy import make_url


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print("usage: url_for.py ADMIN_URL USER PASSWORD", file=sys.stderr)
        return 2
    url = make_url(argv[1]).set(username=argv[2], password=argv[3])
    print(url.render_as_string(hide_password=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
