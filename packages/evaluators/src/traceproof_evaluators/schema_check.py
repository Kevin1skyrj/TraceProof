"""Checks a value against a JSON Schema in a process of its own.

Schemas come from users. A pattern in one can backtrack for hours, and nested references can
take exponential time. Python cannot interrupt either of them, and while they run no other
thread does. So a helper process does the work, and a watchdog written in C ends that process
when it takes too long. Idle helpers are kept, because starting one takes a moment.
"""

from __future__ import annotations

import faulthandler
import json
import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Any

LIMIT_SECONDS = 3.0
_SHOWN = 20


class SchemaTimeout(Exception):
    """The check was stopped."""


@dataclass(frozen=True)
class Violations:
    count: int
    first: list[dict[str, str]]


_idle: list[subprocess.Popen[bytes]] = []
_lock = threading.Lock()


def _start() -> subprocess.Popen[bytes]:
    # -I keeps files of the current directory from being imported. The environment is empty but
    # for what Windows needs, so that provider keys stay out of this process.
    kept = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH") if k in os.environ}
    return subprocess.Popen(  # noqa: S603
        [sys.executable, "-I", "-m", __name__],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=kept,
    )


def _stop(helper: subprocess.Popen[bytes]) -> None:
    helper.kill()
    helper.communicate()


def check(schema: Any, value: Any, limit: float = LIMIT_SECONDS) -> Violations:
    """Raises ``ValueError`` for an unusable schema and ``SchemaTimeout`` after ``limit``."""
    question = json.dumps({"schema": schema, "value": value, "limit": limit}).encode() + b"\n"
    with _lock:
        helper = _idle.pop() if _idle else None
    if helper is None or helper.poll() is not None:
        helper = _start()
    assert helper.stdin and helper.stdout  # noqa: S101  (both are pipes)
    try:
        helper.stdin.write(question)
        helper.stdin.flush()
        line = helper.stdout.readline()
    except OSError:
        line = b""
    except BaseException:
        _stop(helper)
        raise
    if not line.endswith(b"\n"):
        _stop(helper)
        raise SchemaTimeout(f"The schema check did not finish within {limit:g} seconds")
    with _lock:
        _idle.append(helper)
    answer = json.loads(line)
    if "problem" in answer:
        raise ValueError(answer["problem"])
    return Violations(**answer)


def _answer(schema: Any, value: Any) -> dict[str, Any]:
    from jsonschema.validators import validator_for
    from referencing import Registry

    kind = validator_for(schema)
    kind.check_schema(schema)
    # An explicit empty registry, because the default one fetches remote $refs.
    validator = kind(schema, registry=Registry())
    errors = sorted(validator.iter_errors(value), key=lambda e: list(map(str, e.path)))
    first = [{"path": e.json_path, "problem": e.message[:300]} for e in errors[:_SHOWN]]
    return {"count": len(errors), "first": first}


def main() -> None:
    with open(os.devnull, "w") as nowhere:
        for line in sys.stdin.buffer:
            question = json.loads(line)
            faulthandler.dump_traceback_later(question["limit"], exit=True, file=nowhere)
            try:
                answer = _answer(question["schema"], question["value"])
            except Exception as exc:
                answer = {"problem": f"{type(exc).__name__}: {exc}"[:500]}
            finally:
                faulthandler.cancel_dump_traceback_later()
            sys.stdout.write(json.dumps(answer) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
