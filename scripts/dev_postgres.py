"""Run an embedded PostgreSQL for development without Docker. Stop it with Ctrl+C.

    uv run python scripts/dev_postgres.py --data .pgdata --url-file .pgdata.url

Point TRACEPROOF_DATABASE_URL at the printed URL, or TEST_DATABASE_URL to make repeated
test runs start faster. Each test run creates and drops a database of its own.
"""

from __future__ import annotations

import argparse
import threading
from pathlib import Path

import pgserver


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=Path(".pgdata"))
    parser.add_argument("--url-file", type=Path, help="also write the URL to this file")
    args = parser.parse_args()
    server = pgserver.get_server(args.data, cleanup_mode="stop")
    url = server.get_uri()
    print(url, flush=True)
    if args.url_file:
        args.url_file.write_text(url, encoding="utf-8")
    try:
        while True:  # a finite wait, because Windows cannot interrupt an endless one
            threading.Event().wait(1)
    except KeyboardInterrupt:
        pass
    finally:
        server.cleanup()
        if args.url_file:
            args.url_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
