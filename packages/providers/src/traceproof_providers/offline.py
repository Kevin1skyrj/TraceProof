"""Deterministic stand-ins that need no network or key. They are not language models.

They let the whole pipeline run in tests and in demo mode. Scores that come from them say
whether the pipeline works, and nothing about the quality of any real model.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Callable, Iterable

from traceproof_providers.errors import ProviderUnavailable
from traceproof_providers.types import Completion, CompletionRequest, Embeddings, Usage

_WORD = re.compile(r"\w+")
Reply = str | Completion | Exception


def words(text: str) -> list[str]:
    return _WORD.findall(text.casefold())


class HashingEmbedder:
    """Feature hashing over words and character trigrams, scaled to unit length.

    It measures shared spelling. Synonyms look unrelated, and a negation looks similar.
    """

    name = "offline"

    def __init__(self, dimensions: int = 512) -> None:
        self._dimensions = dimensions

    def embed(self, model: str, texts: list[str]) -> Embeddings:
        return Embeddings(vectors=[self._vector(t) for t in texts], model=model)

    def _vector(self, text: str) -> list[float]:
        vector = [0.0] * self._dimensions
        for word in words(text):
            padded = f"^{word}$"
            trigrams = [padded[i : i + 3] for i in range(len(padded) - 2)]
            self._add(vector, word, 1.0)
            for gram in trigrams:
                self._add(vector, "#" + gram, 0.5 / len(trigrams))
        norm = math.sqrt(sum(v * v for v in vector))
        return [v / norm for v in vector] if norm else vector

    def _add(self, vector: list[float], feature: str, weight: float) -> None:
        # Not hash(), which is seeded per process and would change the vectors every run.
        digest = hashlib.blake2b(feature.encode(), digest_size=8).digest()
        sign = 1.0 if digest[0] & 1 else -1.0
        vector[int.from_bytes(digest[1:], "big") % len(vector)] += sign * weight


class ScriptedProvider:
    """Replays fixed replies in order, or computes each one with a function."""

    name = "offline"

    def __init__(self, replies: Iterable[Reply] | Callable[[CompletionRequest], Reply]) -> None:
        if callable(replies):
            self._next = replies
        else:
            queue = iter(replies)
            self._next = lambda _: next(queue, ProviderUnavailable("the script has ended"))
        self.requests: list[CompletionRequest] = []

    def complete(self, request: CompletionRequest) -> Completion:
        self.requests.append(request)
        reply = self._next(request)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, Completion):
            return reply
        prompt = (request.system or "") + "".join(m.content for m in request.messages)
        usage = Usage(input_tokens=len(words(prompt)), output_tokens=len(words(reply)))
        return Completion(text=reply, finish="stop", model=request.model, usage=usage)


_DOCUMENT = re.compile(r"^\[([^\[\]]+)\] (.+)$", re.MULTILINE)
_QUESTION = re.compile(r"^Question: (.+)$", re.MULTILINE)


def extractive_model() -> ScriptedProvider:
    """Answers with the listed document that shares most words with the question.

    It reads lines such as ``[doc-1] text`` and ``Question: ...`` from the prompt, and says
    "I do not know" only when the prompt contains the words "do not know". That makes the
    effect of a prompt change visible without a language model.
    """

    def reply(request: CompletionRequest) -> str:
        prompt = f"{request.system or ''}\n{request.messages[-1].content}"
        question = _QUESTION.findall(prompt)
        wanted = {w for w in words(question[-1] if question else prompt) if len(w) > 3}
        ranked = sorted(
            (-len(wanted & set(words(text))), key, text) for key, text in _DOCUMENT.findall(prompt)
        )
        if ranked and (-ranked[0][0] >= 2 or "do not know" not in prompt):
            return f"{ranked[0][2]} [{ranked[0][1]}]"
        return "I do not know."

    return ScriptedProvider(reply)
