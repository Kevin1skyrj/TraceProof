"""Metrics over an agent's tool calls. Tool selection and arguments are in deterministic.py."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from typing import ClassVar

from pydantic import Field

from traceproof_core.evaluation import EvaluationInput
from traceproof_evaluators.base import Category, Evaluator, Measurement, Unavailable, required


class _Agent(Evaluator):
    category: ClassVar[Category] = "agent"


def longest_common_subsequence(a: Sequence[str], b: Sequence[str]) -> int:
    row = [0] * (len(b) + 1)
    for x in a:
        previous = 0
        for j, y in enumerate(b, 1):
            previous, row[j] = row[j], previous + 1 if x == y else max(row[j], row[j - 1])
    return row[-1]


class ToolSequence(_Agent):
    """Longest common subsequence of tool names, over the length of the longer sequence."""

    name: ClassVar[str] = "tool_sequence"

    def measure(self, case: EvaluationInput) -> Measurement:
        wanted = required(case.expected.tool_calls, "A list of expected tool calls")
        expected = [call.name for call in wanted]
        observed = [call.name for call in case.observed.tool_calls]
        longest = max(len(expected), len(observed))
        score = longest_common_subsequence(expected, observed) / longest if longest else 1.0
        text = "Same order" if score == 1 else "The order of tool calls differs"
        return Measurement(score, text, [{"expected": expected, "observed": observed}])


class UnnecessaryToolCalls(_Agent):
    """1 - (calls beyond the expected ones) / (all calls)."""

    name: ClassVar[str] = "unnecessary_tool_calls"

    def measure(self, case: EvaluationInput) -> Measurement:
        wanted = required(case.expected.tool_calls, "A list of expected tool calls")
        called = Counter(call.name for call in case.observed.tool_calls)
        extra = called - Counter(call.name for call in wanted)
        score = 1 - extra.total() / called.total() if called else 1.0
        return Measurement(
            score,
            f"{extra.total()} of {called.total()} tool calls were unnecessary",
            [{"tool": name, "extra": count} for name, count in sorted(extra.items())],
        )


class ToolExecutionSuccess(_Agent):
    """Fraction of tool calls that returned without an error."""

    name: ClassVar[str] = "tool_execution_success"

    def measure(self, case: EvaluationInput) -> Measurement:
        calls = case.observed.tool_calls
        if not calls:
            raise Unavailable("No tool was called")
        failed = [{"tool": c.name, "error": c.error} for c in calls if c.error is not None]
        text = f"{len(failed)} of {len(calls)} tool calls failed"
        return Measurement(1 - len(failed) / len(calls), text, failed)


class ErrorRecovery(_Agent):
    """Fraction of failed calls followed later by a successful call to the same tool.

    Switching to a different tool is not credited, because rules alone cannot tell whether
    the other tool served the same purpose.
    """

    name: ClassVar[str] = "error_recovery"

    def measure(self, case: EvaluationInput) -> Measurement:
        calls = case.observed.tool_calls
        failed = [i for i, call in enumerate(calls) if call.error is not None]
        if not failed:
            raise Unavailable("No tool call failed")
        stuck = [
            calls[i].name
            for i in failed
            if not any(c.name == calls[i].name and c.error is None for c in calls[i + 1 :])
        ]
        recovered = len(failed) - len(stuck)
        text = f"Recovered from {recovered} of {len(failed)} failed calls"
        return Measurement(recovered / len(failed), text, [{"unrecovered": t} for t in stuck])


class StepCount(_Agent):
    """min(1, max_steps / steps), where a step is one tool call."""

    name: ClassVar[str] = "step_count"
    max_steps: int = Field(ge=1)

    def measure(self, case: EvaluationInput) -> Measurement:
        steps = len(case.observed.tool_calls)
        score = min(1.0, self.max_steps / steps) if steps else 1.0
        return Measurement(score, f"{steps} steps; at most {self.max_steps} allowed")
