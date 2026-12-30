"""Reads recorded application outputs, including traces of the original replay tool."""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

from traceproof_core.evaluation import ToolCall
from traceproof_evaluators.runner import TargetOutput

_LEGACY = {"id", "answer", "tool", "sources", "error"}


def _from_legacy(row: dict[str, Any]) -> dict[str, Any]:
    refused = row["answer"] == "ABSTAIN"
    usage = ("latency_ms", "input_tokens", "output_tokens", "cost_usd")
    return {
        "output": row["answer"],
        "refused": refused,
        "citations": row["sources"],
        "tool_calls": [] if row["tool"] == "none" else [ToolCall(name=row["tool"]).model_dump()],
        "error": row["error"] or None,
        **{name: row.get(name) for name in usage},
    }


def parse_outputs(text: str) -> dict[str, TargetOutput]:
    outputs: dict[str, TargetOutput] = {}
    for number, line in enumerate(text.removeprefix("\ufeff").split("\n"), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                raise ValueError("expected an object with a string id")
            example_id = row["id"]
            fields = {k: v for k, v in row.items() if k != "id"}
            output = TargetOutput.model_validate(
                _from_legacy(row) if row.keys() >= _LEGACY else fields
            )
        except ValidationError as exc:
            first = exc.errors(include_input=False, include_url=False)[0]
            where = ".".join(map(str, first["loc"]))
            raise ValueError(f"Outputs, line {number}: {where}: {first['msg']}") from None
        except (ValueError, RecursionError) as exc:
            raise ValueError(f"Outputs, line {number}: {exc}") from None
        if example_id in outputs:
            raise ValueError(f"Outputs, line {number}: id {example_id!r} is repeated")
        outputs[example_id] = output
    return outputs
