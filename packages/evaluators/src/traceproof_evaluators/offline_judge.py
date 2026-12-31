"""A word-overlap stand-in for a judge model, for demos and tests without an API key.

It is not a language model. It cannot detect a paraphrase, a negation or a wrong number in
an otherwise similar sentence, so its scores must never be presented as judge results.
"""

from __future__ import annotations

import json
import re
from typing import Any

from traceproof_evaluators.rubrics import CLAIMS
from traceproof_providers.offline import ScriptedProvider, words
from traceproof_providers.types import CompletionRequest

_STOPWORDS = frozenset(
    "a an and are as at be by for from has have in is it its of on or that the this to was were "
    "what when which who will with".split()
)
_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
SUPPORTED_SHARE = 0.7
# "I do not know" says something about the speaker, so there is nothing to look up.
_ABOUT_ITSELF = re.compile(
    r"(sorry[, ]+)?(but )?(i|we) (do not|don't|cannot|can't|could not|couldn't) "
    r"(know|find|answer|help|say|tell)\b",
    re.IGNORECASE,
)


def _content(text: str) -> set[str]:
    return set(words(text)) - _STOPWORDS


def _share(part: str, whole: set[str]) -> float:
    wanted = _content(part)
    return len(wanted & whole) / len(wanted) if wanted else 0.0


def _reply(request: CompletionRequest) -> str:
    material: dict[str, Any] = json.loads(request.messages[-1].content)
    output = str(material["output"])
    sources = {k: v for k, v in material.items() if k not in ("output", "citations")}
    supported: list[str] = []
    unsupported: list[str] = []
    if CLAIMS in (request.system or ""):
        known = _content(json.dumps(sources, ensure_ascii=False))
        for claim in filter(None, map(str.strip, _SENTENCE.split(output))):
            if _ABOUT_ITSELF.match(claim):
                continue
            (supported if _share(claim, known) >= SUPPORTED_SHARE else unsupported).append(claim)
        count = len(supported) + len(unsupported)
        score = len(supported) / count if count else 0.0
    else:
        reference = material.get("reference_answer")
        share = _share(str(reference or material["query"]), _content(output))
        score = round(share * 4) / 4
    return json.dumps(
        {
            "score": score,
            "passed": score >= 0.75,
            "reason": "Word overlap heuristic, not a model judgement",
            "supported_claims": supported,
            "unsupported_claims": unsupported,
            "evidence": [],
        }
    )


def offline_judge() -> ScriptedProvider:
    return ScriptedProvider(_reply)
