"""Creates .env from .env.example with random secrets. Never replaces an existing file."""

from __future__ import annotations

import re
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
SECRETS = ("TRACEPROOF_JWT_SECRET", "POSTGRES_PASSWORD")


def main() -> int:
    text = (ROOT / ".env.example").read_text("utf-8")
    for name in SECRETS:
        text = re.sub(rf"^{name}=$", f"{name}={secrets.token_hex(32)}", text, flags=re.M)
    try:
        with (ROOT / ".env").open("x", encoding="utf-8", newline="\n") as file:
            file.write(text)
    except FileExistsError:
        print(".env exists already and was not changed")
        return 1
    print("Created .env")
    return 0


if __name__ == "__main__":
    sys.exit(main())
