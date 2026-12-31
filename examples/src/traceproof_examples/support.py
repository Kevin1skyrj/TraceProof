"""Customer Support Assistant: conversations about the policies of an invented bank.

It finds policies by keyword, answers from them, and says so when they hold no answer. The
two prompt versions differ in one line, which is enough to break that last part.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from functools import cache
from importlib.resources import files
from typing import Any, TypedDict

from traceproof_core.datasets import Example
from traceproof_core.prompts import render
from traceproof_examples.retrieval import Index
from traceproof_examples.runtime import call_model, citations, is_refusal, tracer
from traceproof_providers import CompletionRequest, Message
from traceproof_providers.offline import extractive_model

TOP_K = 3
_HEAD = "You answer questions of bank customers. Use only the policies below.\n"
_ABSTAIN = "If the policies do not contain the answer, say that you do not know.\n"
_TAIL = (
    "Cite the id of each policy you use in square brackets.\n\n{{documents}}\n\nQuestion: {{query}}"
)
PROMPTS = {
    "v1": _HEAD + _ABSTAIN + _TAIL,
    # A "shorter" prompt that lost the line about not knowing.
    "v2": _HEAD + _TAIL,
}


class Turn(TypedDict):
    role: str
    content: str


@cache
def policies() -> dict[str, str]:
    text = files(__package__).joinpath("data/policies.json").read_text("utf-8")
    loaded: dict[str, str] = json.loads(text)
    return loaded


@cache
def _index() -> Index:
    return Index(policies())


def answer(
    question: str,
    history: Sequence[Turn] = (),
    *,
    prompt: str = "v1",
    session_id: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    trace = tracer().trace(
        "support-assistant", session_id=session_id, user_id=user_id, tags=["support"]
    )
    with trace as root:
        root.set_input({"question": question, "history": list(history)})
        # "And abroad?" means nothing by itself, so the previous question goes along.
        earlier = [turn["content"] for turn in history if turn["role"] == "user"][-1:]
        query = " ".join([*earlier, question])
        with tracer().span("find-policies", kind="retrieval", input=query) as span:
            found = _index().search(query, "keyword", TOP_K)
            span.set_output({"documents": [d.model_dump() for d in found]})
        listed = "\n".join(f"[{d.id}] {d.text}" for d in found)
        content = render(PROMPTS[prompt], {"documents": listed, "query": query})
        messages = [
            Message.model_validate({"role": t["role"], "content": t["content"]}) for t in history
        ]
        request = CompletionRequest(
            model="extractive",
            messages=[*messages, Message(role="user", content=content)],
            max_output_tokens=1_000,
        )
        reply = call_model("write-answer", request, extractive_model(), prompt).text
        root.set_output(reply)
        return {
            "output": reply,
            "citations": citations(reply),
            "retrieved": [d.model_dump() for d in found],
            "refused": is_refusal(reply),
            "trace_id": root.trace_id,
        }


def target(example: Example) -> dict[str, Any]:
    return answer(example.query, example.context.get("history", ()))


def target_v2(example: Example) -> dict[str, Any]:
    """The planted regression, to see a quality gate catch it."""
    return answer(example.query, example.context.get("history", ()), prompt="v2")
