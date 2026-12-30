"""Turn arbitrary application values into bounded, redacted JSON."""

from __future__ import annotations

import dataclasses
import math
import re
import sys
from collections.abc import Callable, Mapping
from datetime import date, datetime
from enum import Enum
from typing import Any

Redactor = Callable[[Any], Any]
REDACTED = "[REDACTED]"
MAX_DEPTH = 12
MAX_ITEMS = 1_000

# Matches whole key names, so "token" is redacted while "input_tokens" is kept.
_SENSITIVE_KEY = re.compile(
    r"^(.*[-_])?(password|passwd|secret|api[-_]?key|authorization|credentials?|cookie"
    r"|(access|refresh|auth|id|session|bearer)[-_]?token|token|private[-_]?key)$",
    re.IGNORECASE,
)


def redact_sensitive_keys(value: Any) -> Any:
    """Default redactor: masks values by key name. It does not inspect free text."""
    if isinstance(value, dict):
        return {
            k: REDACTED if _SENSITIVE_KEY.match(k) else redact_sensitive_keys(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive_keys(v) for v in value]
    return value


def _keep(values: list[Any]) -> int:
    return len(values) if len(values) <= MAX_ITEMS + 1 else MAX_ITEMS


def to_jsonable(value: Any, max_chars: int, depth: int = 0) -> Any:
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, Enum):
        return to_jsonable(value.value, max_chars, depth)
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        # PostgreSQL text and JSONB cannot store NUL.
        value = value.replace("\x00", "\ufffd")
        extra = len(value) - max_chars
        return value if extra <= 0 else f"{value[:max_chars]}… [{extra} characters truncated]"
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, bytes | bytearray | memoryview):
        return f"<{len(value)} bytes>"
    if depth >= MAX_DEPTH:
        return f"<{type(value).__name__}: nested too deeply>"
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        value = {f.name: getattr(value, f.name) for f in dataclasses.fields(value)}
    elif callable(dump := getattr(value, "model_dump", None)):
        value = dump()
    if isinstance(value, Mapping):
        items = list(value.items())
        # One spare slot keeps this idempotent once a marker has been added.
        out = {str(k): to_jsonable(v, max_chars, depth + 1) for k, v in items[: _keep(items)]}
        if len(items) > MAX_ITEMS + 1:
            out["…"] = f"{len(items) - MAX_ITEMS} entries truncated"
        return out
    if isinstance(value, list | tuple | set | frozenset):
        values = list(value)
        listed = [to_jsonable(v, max_chars, depth + 1) for v in values[: _keep(values)]]
        if len(values) > MAX_ITEMS + 1:
            listed.append(f"… {len(values) - MAX_ITEMS} items truncated")
        return listed
    return to_jsonable(repr(value), max_chars, depth)


def capture(value: Any, redactor: Redactor | None, max_chars: int) -> Any:
    """Serialize, then redact. Any failure hides the value instead of leaking or raising."""
    try:
        # Truncate after redacting: a secret cut in half no longer matches a pattern.
        safe = to_jsonable(value, sys.maxsize)
        return to_jsonable(safe if redactor is None else redactor(safe), max_chars)
    except Exception as exc:
        return f"[not captured: {type(exc).__name__}]"
