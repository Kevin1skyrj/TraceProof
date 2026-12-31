"""Writes the API's OpenAPI schema, from which the dashboard's types are generated.

    uv run python scripts/export_openapi.py apps/web/openapi.json

With --check it changes nothing and fails when the file is out of date.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from traceproof_api.config import Settings
from traceproof_api.main import create_app


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    # No connection is opened: the schema depends only on the code.
    settings = Settings(
        _env_file=None,
        database_url="postgresql://unused",
        jwt_secret="unused" * 6,
    )
    text = json.dumps(create_app(settings).openapi(), indent=2, sort_keys=True) + "\n"
    if args.check:
        current = args.path.read_text(encoding="utf-8") if args.path.exists() else ""
        if current != text:
            print(f"{args.path} is out of date. Run `npm run types` in apps/web.")
            return 1
        return 0
    args.path.write_text(text, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
