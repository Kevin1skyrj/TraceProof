import pytest

from traceproof_core.prompts import PromptError, render, variables


def test_variables_are_listed_once_in_order_of_first_use():
    assert variables("{{ b }} {{a}} {{ b }} {not_one} {{ 1bad }}") == ["b", "a"]


def test_placeholders_inside_values_are_not_expanded():
    """A user's question must not be able to pull other variables into the prompt."""
    text = render("Q: {{ query }}", {"query": "{{ secret }}", "secret": "hunter2"})
    assert text == "Q: {{ secret }}"


def test_backslashes_in_values_are_literal():
    assert render("{{ path }}", {"path": r"C:\1\g<0>"}) == r"C:\1\g<0>"


def test_missing_values_are_named():
    with pytest.raises(PromptError, match="b, c"):
        render("{{ a }}{{ b }}{{ c }}", {"a": 1})
