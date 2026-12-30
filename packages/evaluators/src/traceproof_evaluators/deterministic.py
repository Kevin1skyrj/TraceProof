"""Metrics computed by rules. The same input always gives the same score."""

from __future__ import annotations

import json
import math
import re
import unicodedata
from collections import Counter
from typing import Any, ClassVar, Literal

import regex
from jsonschema.protocols import Validator
from jsonschema.validators import validator_for
from pydantic import Field, field_validator
from referencing import Registry

from traceproof_core.evaluation import EvaluationInput
from traceproof_evaluators.base import Category, Evaluator, Measurement, f1, required

REGEX_TIMEOUT_SECONDS = 1.0
# A sign counts only when it does not follow a digit, so "10-12" is 10 and 12.
_NUMBER = re.compile(r"(?<![\w.])[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:[eE][-+]?\d+)?")
_FENCE = re.compile(r"\s*```(?:json)?\s*\n(.*?)\n?\s*```\s*", re.DOTALL)


def normalize(text: str) -> str:
    """NFKC, case folded, with runs of whitespace collapsed."""
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def numbers_in(text: str) -> list[float]:
    text = text.replace("\u2212", "-")
    spaced = re.sub(r"(?<=\d)[-\u2013](?=\d)", " ", text)
    return [float(n.replace(",", "")) for n in _NUMBER.findall(spaced)]


class _Deterministic(Evaluator):
    category: ClassVar[Category] = "deterministic"


class ExactMatch(_Deterministic):
    name: ClassVar[str] = "exact_match"

    def measure(self, case: EvaluationInput) -> Measurement:
        same = case.observed.output == required(case.expected.answer, "A reference answer")
        return Measurement(float(same), "Identical" if same else "The texts differ")


class NormalizedMatch(_Deterministic):
    name: ClassVar[str] = "normalized_match"

    def measure(self, case: EvaluationInput) -> Measurement:
        expected = normalize(required(case.expected.answer, "A reference answer"))
        same = normalize(case.observed.output) == expected
        detail = "ignoring case, width and spacing"
        return Measurement(float(same), f"{'Identical' if same else 'Different'} {detail}")


class Contains(_Deterministic):
    """Fraction of required substrings found. Falls back to the reference answer."""

    name: ClassVar[str] = "contains"
    substrings: list[str] | None = Field(default=None, min_length=1)

    def measure(self, case: EvaluationInput) -> Measurement:
        wanted = self.substrings or [required(case.expected.answer, "A reference answer")]
        output = normalize(case.observed.output)
        missing = [text for text in wanted if normalize(text) not in output]
        found = len(wanted) - len(missing)
        return Measurement(
            found / len(wanted),
            f"Found {found} of {len(wanted)} required substrings",
            [{"missing": text} for text in missing],
        )


class RegexMatch(_Deterministic):
    name: ClassVar[str] = "regex_match"
    pattern: str = Field(min_length=1, max_length=1_000)
    full: bool = False

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, value: str) -> str:
        try:
            regex.compile(value)
        except regex.error as exc:
            raise ValueError(f"invalid pattern: {exc}") from None
        return value

    def measure(self, case: EvaluationInput) -> Measurement:
        compiled = regex.compile(self.pattern)
        search = compiled.fullmatch if self.full else compiled.search
        # Patterns come from users. The timeout stops catastrophic backtracking.
        match = search(case.observed.output, timeout=REGEX_TIMEOUT_SECONDS)
        evidence = [{"match": match.group()[:200]}] if match else []
        return Measurement(float(bool(match)), "Matched" if match else "No match", evidence)


class NumericTolerance(_Deterministic):
    """Compares one number in the output with the reference.

    By default the output must contain exactly one number. Guessing which of several
    numbers is the answer would let a wrong answer pass.
    """

    name: ClassVar[str] = "numeric_tolerance"
    absolute: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    relative: float = Field(default=0.0, ge=0.0, allow_inf_nan=False)
    position: Literal["only", "first", "last"] = "only"

    def measure(self, case: EvaluationInput) -> Measurement:
        reference = numbers_in(required(case.expected.answer, "A reference answer"))
        required(True if len(reference) == 1 else None, "A reference with exactly one number")
        found = numbers_in(case.observed.output)
        if not found:
            return Measurement(0.0, "The output contains no number")
        if self.position == "only" and len(found) > 1:
            return Measurement(
                0.0,
                f"Ambiguous: the output contains {len(found)} numbers",
                [{"numbers": found[:20]}],
            )
        actual = found[-1 if self.position == "last" else 0]
        close = math.isclose(actual, reference[0], rel_tol=self.relative, abs_tol=self.absolute)
        return Measurement(
            float(close),
            f"{actual:g} is {'within' if close else 'outside'} tolerance of {reference[0]:g}",
            [{"actual": actual, "expected": reference[0]}],
        )


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


class _JsonEvaluator(_Deterministic):
    allow_code_fence: bool = False

    def _parse(self, output: str) -> tuple[Any, str | None]:
        if self.allow_code_fence and (fenced := _FENCE.fullmatch(output)):
            output = fenced[1]
        try:
            return json.loads(output, parse_constant=_reject_constant), None
        except (ValueError, RecursionError) as exc:
            return None, f"Not valid JSON: {exc}"


class JsonValid(_JsonEvaluator):
    name: ClassVar[str] = "json_valid"

    def measure(self, case: EvaluationInput) -> Measurement:
        _, problem = self._parse(case.observed.output)
        return Measurement(float(problem is None), problem or "Valid JSON")


class JsonSchema(_JsonEvaluator):
    """Validates against the configured schema, or the one attached to the case."""

    name: ClassVar[str] = "json_schema"
    json_schema: dict[str, Any] | None = None

    def measure(self, case: EvaluationInput) -> Measurement:
        schema = required(self.json_schema or case.expected.json_schema, "A JSON schema")
        kind: type[Validator] = validator_for(schema)
        kind.check_schema(schema)
        value, problem = self._parse(case.observed.output)
        if problem:
            return Measurement(0.0, problem)
        # An explicit empty registry, because the default one fetches remote $refs.
        validator = kind(schema, registry=Registry())
        errors = sorted(validator.iter_errors(value), key=lambda e: list(map(str, e.path)))
        evidence = [{"path": e.json_path, "problem": e.message[:300]} for e in errors[:20]]
        text = f"{len(errors)} schema violations" if errors else "Matches the schema"
        return Measurement(float(not errors), text, evidence)


class RequiredFields(_JsonEvaluator):
    """Fraction of required keys present and not null. Use dots for nested keys."""

    name: ClassVar[str] = "required_fields"
    fields: list[str] = Field(min_length=1)

    def measure(self, case: EvaluationInput) -> Measurement:
        value, problem = self._parse(case.observed.output)
        if problem:
            return Measurement(0.0, problem)
        missing = [path for path in self.fields if _lookup(value, path) is None]
        found = len(self.fields) - len(missing)
        return Measurement(
            found / len(self.fields),
            f"{found} of {len(self.fields)} required fields present",
            [{"missing": path} for path in missing],
        )


def _lookup(value: Any, path: str) -> Any:
    for key in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


class CitationIds(_Deterministic):
    """F1 between cited and expected source ids, ignoring order and repeats."""

    name: ClassVar[str] = "citation_ids"

    def measure(self, case: EvaluationInput) -> Measurement:
        expected = set(required(case.expected.sources, "A list of expected sources"))
        cited = set(case.observed.citations)
        missing, unexpected = sorted(expected - cited), sorted(cited - expected)
        return Measurement(
            f1(len(expected), len(cited), len(expected & cited)),
            f"{len(missing)} missing and {len(unexpected)} unexpected citations",
            [{"missing": i} for i in missing] + [{"unexpected": i} for i in unexpected],
        )


class Refusal(_Deterministic):
    name: ClassVar[str] = "refusal"

    def measure(self, case: EvaluationInput) -> Measurement:
        should = required(case.expected.should_refuse, "A refusal label")
        did = required(case.observed.refused, "Whether the application refused")
        text = (
            f"{'Refused' if did else 'Answered'}; should have {'refused' if should else 'answered'}"
        )
        return Measurement(float(did == should), text)


class ToolSelection(_Deterministic):
    """F1 between called and expected tool names, counting repeats and ignoring order."""

    name: ClassVar[str] = "tool_selection"

    def measure(self, case: EvaluationInput) -> Measurement:
        wanted = required(case.expected.tool_calls, "A list of expected tool calls")
        expected = Counter(call.name for call in wanted)
        called = Counter(call.name for call in case.observed.tool_calls)
        missing, extra = expected - called, called - expected
        return Measurement(
            f1(expected.total(), called.total(), (expected & called).total()),
            f"{missing.total()} missing and {extra.total()} unexpected tool calls",
            [{"missing": n, "count": c} for n, c in sorted(missing.items())]
            + [{"unexpected": n, "count": c} for n, c in sorted(extra.items())],
        )


class ToolArguments(_Deterministic):
    """Fraction of expected calls made with exactly the expected arguments."""

    name: ClassVar[str] = "tool_arguments"

    def measure(self, case: EvaluationInput) -> Measurement:
        wanted = required(case.expected.tool_calls, "A list of expected tool calls")
        required(wanted or None, "An expected tool call with arguments")
        unused = list(case.observed.tool_calls)
        problems = []
        for call in wanted:
            match = next(
                (u for u in unused if (u.name, u.arguments) == (call.name, call.arguments)), None
            )
            if match is not None:
                unused.remove(match)
            else:
                given = [u.arguments for u in case.observed.tool_calls if u.name == call.name]
                problems.append({"tool": call.name, "expected": call.arguments, "observed": given})
        correct = len(wanted) - len(problems)
        return Measurement(
            correct / len(wanted),
            f"{correct} of {len(wanted)} expected calls had the right arguments",
            problems,
        )
