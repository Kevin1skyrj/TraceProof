"""How evaluators find their providers, keys and prices."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from traceproof_cli.outputs import parse_outputs
from traceproof_core.gates import EvaluationConfig, Price
from traceproof_evaluators.setup import (
    MissingCredential,
    build_evaluators,
    resources_from_environment,
)
from traceproof_providers import Usage


@pytest.mark.parametrize(
    ("name", "variable"),
    [
        ("anthropic", "ANTHROPIC_API_KEY"),
        ("gemini", "GEMINI_API_KEY"),
        ("openai", "OPENAI_API_KEY"),
    ],
)
def test_a_hosted_provider_without_its_key_names_the_variable(name, variable) -> None:
    with pytest.raises(MissingCredential, match=variable):
        resources_from_environment(env={}).chat(name)
    assert resources_from_environment(env={variable: "k"}).chat(name).name


def test_local_servers_need_no_key() -> None:
    env = {"OPENAI_BASE_URL": "http://localhost:8000/v1", "OLLAMA_BASE_URL": ""}
    resources = resources_from_environment(env=env)
    assert resources.chat("openai").name and resources.chat("ollama").name


def test_unusable_providers_are_refused() -> None:
    resources = resources_from_environment(env={"ANTHROPIC_API_KEY": "k"})
    with pytest.raises(ValueError, match="no embeddings"):
        resources.embedding("anthropic")
    with pytest.raises(ValueError, match="Unknown provider"):
        resources.chat("nobody")


def test_a_missing_judge_key_stops_the_run_before_it_starts() -> None:
    judge = {"name": "groundedness", "config": {"provider": "anthropic", "model": "m"}}
    config = EvaluationConfig.model_validate({"dataset": "d", "evaluators": [judge]})
    with pytest.raises(MissingCredential):
        build_evaluators(config, env={})


def test_only_configured_prices_give_a_cost() -> None:
    usage = Usage(input_tokens=1_000_000, output_tokens=500_000)
    price = resources_from_environment({"openai/m": Price(input=2, output=4)}, {}).price
    assert price("openai", "m", usage) == 4.0
    assert price("openai", "other", usage) is None, "an unknown price is not zero"
    assert price("openai", "m", Usage(input_tokens=None, output_tokens=1)) is None
    assert price("offline", "any", usage) == 0.0
    with pytest.raises(ValidationError):
        Price(input=-1)


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("[1]", "expected an object"),
        ('{"output": "x"}', "string id"),
        ("{", "line 2"),
        ('{"id": "b", "output": "x", "latency_ms": "slow"}', "latency_ms"),
        ('{"id": "a", "output": "again"}', "repeated"),
    ],
)
def test_bad_recorded_outputs_are_reported_with_their_line(line, message) -> None:
    good = json.dumps({"id": "a", "output": "x"})
    with pytest.raises(ValueError, match=message) as error:
        parse_outputs(f"{good}\n{line}\n")
    assert "line 2" in str(error.value)
