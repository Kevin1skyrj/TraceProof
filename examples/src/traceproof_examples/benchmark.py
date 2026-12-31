"""Sends each case of the benchmark to the demo application that it is about."""

from __future__ import annotations

from typing import Any

from traceproof_core.datasets import Example
from traceproof_examples import agent, complaints, support

_APPS = {
    "support": support.target,
    "complaints": complaints.target,
    "triage": complaints.target_triage,
    "agent": agent.target,
}


def target(example: Example) -> dict[str, Any]:
    return _APPS[example.context["app"]](example)
