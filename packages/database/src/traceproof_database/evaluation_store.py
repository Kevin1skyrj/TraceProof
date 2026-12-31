"""Reads and writes experiment data in terms of the core types."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from traceproof_core.datasets import Example
from traceproof_core.evaluation import EvaluationResult
from traceproof_core.experiments import ExperimentConfig
from traceproof_core.runs import CaseRun, Run
from traceproof_database import models as m


def example_row(example: Example) -> dict[str, Any]:
    data = example.model_dump(mode="json")
    return {
        "external_id": data["id"],
        "input": {"query": data["query"], "context": data["context"]},
        **{k: data[k] for k in ("expected", "category", "difficulty", "split", "provenance")},
        "criteria": data["criteria"],
    }


def to_example(row: m.DatasetExample) -> Example:
    return Example(
        id=row.external_id,
        query=row.input["query"],
        context=row.input["context"],
        expected=row.expected,
        category=row.category,
        difficulty=row.difficulty,
        split=row.split,
        provenance=row.provenance,
        criteria=row.criteria,
    )


def insert_examples(db: Session, version: m.DatasetVersion, examples: Sequence[Example]) -> None:
    owner = {"project_id": version.project_id, "dataset_version_id": version.id}
    rows = [{"id": uuid.uuid4(), **owner, **example_row(e)} for e in examples]
    db.execute(insert(m.DatasetExample), rows)


def examples_of(db: Session, version_id: uuid.UUID) -> list[m.DatasetExample]:
    query = select(m.DatasetExample).where(m.DatasetExample.dataset_version_id == version_id)
    return list(db.scalars(query.order_by(m.DatasetExample.external_id)))


def save_output(
    db: Session, run: m.ExperimentRun, example_id: uuid.UUID, observed: Mapping[str, Any]
) -> None:
    """``observed`` is an Observation plus usage. The first output for an example wins."""
    values = dict(observed)
    usage = {k: values.pop(k, None) for k in ("latency_ms", "input_tokens", "output_tokens")}
    cost = values.pop("cost_usd", None)
    db.execute(
        pg_insert(m.RunOutput)
        .values(
            id=uuid.uuid4(),
            project_id=run.project_id,
            experiment_run_id=run.id,
            example_id=example_id,
            observed=values,
            cost_usd=None if cost is None else Decimal(str(cost)),
            **usage,
        )
        .on_conflict_do_nothing(index_elements=["experiment_run_id", "example_id"])
    )


def output_values(row: m.RunOutput) -> dict[str, Any]:
    return {
        **row.observed,
        "latency_ms": row.latency_ms,
        "input_tokens": row.input_tokens,
        "output_tokens": row.output_tokens,
        "cost_usd": None if row.cost_usd is None else float(row.cost_usd),
    }


def save_results(
    db: Session,
    run: m.ExperimentRun,
    example_id: uuid.UUID,
    results: Sequence[EvaluationResult],
    trace_external_id: str | None = None,
) -> bool:
    """Returns False when these results were already stored by an earlier attempt.

    The link to a trace is left out when the trace has not arrived or was deleted.
    """
    trace_id = None
    if trace_external_id:
        trace_id = db.scalar(
            select(m.Trace.id)
            .where(m.Trace.project_id == run.project_id, m.Trace.external_id == trace_external_id)
            .with_for_update(key_share=True)
        )
    rows = [
        {
            "id": uuid.uuid4(),
            "project_id": run.project_id,
            "experiment_run_id": run.id,
            "example_id": example_id,
            "trace_id": trace_id,
            **r.model_dump(exclude={"outcome", "cost_usd"}),
            "outcome": r.outcome.value,
            "cost_usd": None if r.cost_usd is None else Decimal(str(r.cost_usd)),
        }
        for r in results
    ]
    statement = (
        pg_insert(m.EvaluationResultRow)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_evaluation_results_natural_key")
        # rowcount is not reliable for this kind of insert
        .returning(m.EvaluationResultRow.id)
    )
    return bool(db.scalars(statement).all())


def load_run(db: Session, run: m.ExperimentRun) -> Run:
    """Rebuilds a finished run. Raises ValueError when it has no results."""
    experiment = db.get_one(m.Experiment, run.experiment_id)
    version = db.get_one(m.DatasetVersion, experiment.dataset_version_id)
    dataset = db.get_one(m.Dataset, version.dataset_id)
    config = ExperimentConfig.model_validate(experiment.config)
    outputs = {
        o.example_id: o
        for o in db.scalars(select(m.RunOutput).where(m.RunOutput.experiment_run_id == run.id))
    }
    results: dict[uuid.UUID, list[EvaluationResult]] = defaultdict(list)
    fields = set(EvaluationResult.model_fields) - {"cost_usd"}
    for row in db.scalars(
        select(m.EvaluationResultRow)
        .where(m.EvaluationResultRow.experiment_run_id == run.id)
        .order_by(m.EvaluationResultRow.evaluator)
    ):
        cost = None if row.cost_usd is None else float(row.cost_usd)
        values = {name: getattr(row, name) for name in fields}
        results[row.example_id].append(EvaluationResult(**values, cost_usd=cost))
    cases = []
    for example in examples_of(db, version.id):
        output = outputs.get(example.id)
        if output is None or example.id not in results:
            continue  # a cancelled job stops partway
        values = output_values(output)
        cases.append(
            CaseRun(
                example_id=example.external_id,
                query=example.input["query"],
                category=example.category,
                results=results[example.id],
                **{
                    k: values[k]
                    for k in (
                        "output",
                        "error",
                        "latency_ms",
                        "input_tokens",
                        "output_tokens",
                        "cost_usd",
                    )
                },
            )
        )
    if not cases:
        raise ValueError("The run has no results")
    return Run(
        name=f"{experiment.name} #{run.run_number}",
        dataset=f"{dataset.name} v{version.version}",
        dataset_hash=version.content_hash,
        source=config.source,
        config=experiment.config,
        evaluators=config.evaluators,
        cases=cases,
    )
