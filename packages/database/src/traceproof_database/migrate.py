"""Migration commands: ``python -m traceproof_database.migrate upgrade``."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from alembic import command
from alembic.config import Config


def normalize_url(url: str) -> str:
    """Select the psycopg 3 driver for plain ``postgresql://`` URLs."""
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url.removeprefix(prefix)
    return url


def alembic_config(url: str) -> Config:
    config = Config()
    config.set_main_option(
        "script_location", str(Path(__file__).parent / "migrations").replace("%", "%%")
    )
    config.set_main_option("path_separator", "os")
    # ConfigParser treats % as interpolation, and passwords are often percent-encoded.
    config.set_main_option("sqlalchemy.url", normalize_url(url).replace("%", "%%"))
    return config


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["upgrade", "downgrade", "check", "revision"])
    parser.add_argument("target", nargs="?", help="revision, or the message for `revision`")
    args = parser.parse_args()
    config = alembic_config(os.environ["DATABASE_URL"])
    if args.action == "upgrade":
        command.upgrade(config, args.target or "head")
    elif args.action == "downgrade":
        if not args.target:
            parser.error("downgrade needs an explicit target revision")
        command.downgrade(config, args.target)
    elif args.action == "check":
        command.check(config)
    else:
        command.revision(config, message=args.target, autogenerate=True)


if __name__ == "__main__":
    main()
