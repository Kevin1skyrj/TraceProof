"""Run the API and a worker without Docker or Redis. Stop them with Ctrl+C.

    uv run python scripts/dev_stack.py

Uses TRACEPROOF_DATABASE_URL, or else an embedded PostgreSQL that keeps its data in .pgdata.
The dashboard runs next to it: ``npm run dev`` in apps/web.
"""

from __future__ import annotations

import argparse
import os
import secrets
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--data", type=Path, default=Path(".pgdata"))
    args = parser.parse_args()
    env = dict(os.environ)
    with ExitStack() as stack:
        if not env.get("TRACEPROOF_DATABASE_URL"):
            import pgserver

            server = pgserver.get_server(  # type: ignore[attr-defined]
                args.data, cleanup_mode="stop"
            )
            stack.callback(server.cleanup)
            env["TRACEPROOF_DATABASE_URL"] = server.get_uri()
        if not env.get("TRACEPROOF_JWT_SECRET"):
            # A new secret on each start signs everyone out, which is safe and fine here.
            env["TRACEPROOF_JWT_SECRET"] = secrets.token_hex(32)
        python = sys.executable
        migrate = [python, "-m", "traceproof_database.migrate", "upgrade"]
        subprocess.run(  # noqa: S603
            migrate, env=env | {"DATABASE_URL": env["TRACEPROOF_DATABASE_URL"]}, check=True
        )
        api = ["uvicorn", "traceproof_api.main:create_app", "--factory", "--port", str(args.port)]
        running = [
            subprocess.Popen([python, "-m", *command], env=env)  # noqa: S603
            for command in (api, ["traceproof_worker.local"])
        ]
        for process in running:
            stack.callback(process.wait)
            stack.callback(process.terminate)
        print(f"API: http://localhost:{args.port}/docs", flush=True)
        try:
            while all(p.poll() is None for p in running):
                time.sleep(0.5)
        except KeyboardInterrupt:
            return 0
        print("A process stopped, so the others are stopped too.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
