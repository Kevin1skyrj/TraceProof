"""A small support assistant whose prompt can be broken on purpose.

``simulated_model`` is a rule-based stand-in, not a language model. It follows the two
instructions it knows how to look for, which is enough to show how removing one line from a
prompt changes behaviour and how the quality gate catches it. No real model is measured.
"""

from __future__ import annotations

import re

from traceproof_core.datasets import Example

DOCUMENTS = {
    "fees/late": "The late payment fee is 25 dollars.",
    "fees/abroad": "Card payments abroad cost 2 percent of the amount.",
    "cards/replace": "A replacement card arrives in 5 working days.",
    "cards/limit": "The daily withdrawal limit is 500 dollars.",
    "account/close": "Closing an account takes 10 working days.",
    "account/joint": "A joint account needs identification from both holders.",
}
ABSTAIN = "If the documents do not contain the answer, say that you do not know."
CITE = "Cite the id of every document you use."
GOOD_PROMPT = f"Answer customer questions from the documents.\n{ABSTAIN}\n{CITE}"
# The planted regression: a "simplified" prompt that dropped the line about abstaining.
BAD_PROMPT = f"Answer customer questions from the documents.\n{CITE}"

_COMMON = set(
    "a an and are can do does for from how i in is it many much my of on the to what".split()
)


def _words(text: str) -> set[str]:
    return {w.removesuffix("s") for w in re.findall(r"[a-z]+", text.lower())} - _COMMON


def simulated_model(prompt: str, question: str) -> dict[str, object]:
    ranked = sorted(DOCUMENTS, key=lambda d: (-len(_words(question) & _words(DOCUMENTS[d])), d))
    best = ranked[0]
    found = len(_words(question) & _words(DOCUMENTS[best])) >= 2
    refuse = not found and ABSTAIN in prompt
    return {
        "output": "I do not know." if refuse else DOCUMENTS[best],
        "refused": refuse,
        "citations": [best] if CITE in prompt and not refuse else [],
        "retrieved": [{"id": d, "text": DOCUMENTS[d]} for d in ranked[:3]],
    }


def good(example: Example) -> dict[str, object]:
    return simulated_model(GOOD_PROMPT, example.query)


def bad(example: Example) -> dict[str, object]:
    return simulated_model(BAD_PROMPT, example.query)
