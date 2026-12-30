"""Finds evaluators by name and builds them from stored configuration."""

from __future__ import annotations

import inspect
from typing import Any

from traceproof_evaluators import agent, deterministic, judge, rag, semantic
from traceproof_evaluators.base import Evaluator, Resources

_registry: dict[str, type[Evaluator]] = {}


def register[E: Evaluator](kind: type[E]) -> type[E]:
    """Add a custom evaluator. Usable as a class decorator."""
    if _registry.setdefault(kind.name, kind) is not kind:
        raise ValueError(f"An evaluator named {kind.name!r} is already registered")
    return kind


def available() -> dict[str, type[Evaluator]]:
    return dict(sorted(_registry.items()))


def create(
    name: str, config: dict[str, Any] | None = None, resources: Resources | None = None
) -> Evaluator:
    if name not in _registry:
        raise ValueError(f"Unknown evaluator {name!r}")
    evaluator = _registry[name].model_validate(config or {})
    return evaluator.bind(resources) if resources else evaluator


for _module in (deterministic, semantic, judge, rag, agent):
    for _, _kind in inspect.getmembers(_module, inspect.isclass):
        if (
            issubclass(_kind, Evaluator)
            and _kind.__module__ == _module.__name__
            and not _kind.__name__.startswith("_")
        ):
            register(_kind)
