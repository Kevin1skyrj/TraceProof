"""Prompt templates with ``{{ variable }}`` placeholders and no logic."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_]\w*)\s*\}\}")


class PromptError(ValueError):
    pass


def variables(template: str) -> list[str]:
    """Names in order of first use."""
    return list(dict.fromkeys(_PLACEHOLDER.findall(template)))


def render(template: str, values: Mapping[str, Any]) -> str:
    """Fills every placeholder in one pass, so placeholders inside a value stay as text."""
    missing = [name for name in variables(template) if name not in values]
    if missing:
        raise PromptError(f"No value for: {', '.join(missing)}")
    return _PLACEHOLDER.sub(lambda match: str(values[match[1]]), template)
