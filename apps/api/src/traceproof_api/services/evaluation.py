"""Datasets, prompts, experiments and evaluation jobs."""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from traceproof_api import evaluation_schemas as s
from traceproof_api.errors import ApiError, not_found
from traceproof_core.datasets import Example, content_hash, digest
from traceproof_core.evaluation import JobStatus
from traceproof_core.experiments import ExperimentConfig
from traceproof_core.gates import EvaluationConfig, check_gates
from traceproof_core.prompts import PromptError, render, variables
from traceproof_core.reports import to_html, to_json, to_junit, to_markdown
from traceproof_core.runs import Change, EvaluatorSpec, IncompatibleRuns, compare
from traceproof_database import models as m
from traceproof_database.evaluation_store import (
    examples_of,
    insert_examples,
    load_run,
    output_values,
    save_output,
    to_example,
)
from traceproof_evaluators.registry import available, create


def invalid(message: str) -> ApiError:
    return ApiError(422, "validation_error", message)


def _add_named(db: Session, row: m.Dataset | m.PromptTemplate, what: str) -> None:
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(
            409, "name_taken", f"The project already has a {what} with this name"
        ) from None


# --- Datasets ----------------------------------------------------------------------------


def versions_of(db: Session, dataset_id: uuid.UUID) -> list[m.DatasetVersion]:
    return versions_by_dataset(db, [dataset_id])[dataset_id]


def versions_by_dataset(
    db: Session, dataset_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[m.DatasetVersion]]:
    """Newest first, in one query for a whole page of datasets."""
    found: dict[uuid.UUID, list[m.DatasetVersion]] = {key: [] for key in dataset_ids}
    query = select(m.DatasetVersion).where(m.DatasetVersion.dataset_id.in_(dataset_ids))
    for row in db.scalars(query.order_by(m.DatasetVersion.version.desc())):
        found[row.dataset_id].append(row)
    return found


def create_dataset(
    db: Session, project: m.Project, name: str, description: str, body: s.DatasetVersionIn
) -> m.Dataset:
    dataset = m.Dataset(project_id=project.id, name=name, description=description)
    _add_named(db, dataset, "dataset")
    _add_version(db, dataset, 1, body)
    db.commit()
    return dataset


def _add_version(
    db: Session, dataset: m.Dataset, number: int, body: s.DatasetVersionIn
) -> m.DatasetVersion:
    version = m.DatasetVersion(
        project_id=dataset.project_id,
        dataset_id=dataset.id,
        version=number,
        content_hash=content_hash(body.examples),
        example_count=len(body.examples),
        note=body.note,
    )
    db.add(version)
    db.flush()
    insert_examples(db, version, body.examples)
    return version


def add_dataset_version(
    db: Session, dataset: m.Dataset, body: s.DatasetVersionIn
) -> m.DatasetVersion:
    """Uploading the current content again returns the current version."""
    # Locking the parent makes concurrent uploads take consecutive numbers.
    db.execute(select(m.Dataset.id).where(m.Dataset.id == dataset.id).with_for_update())
    latest = versions_of(db, dataset.id)[0]
    if latest.content_hash == content_hash(body.examples):
        return latest
    version = _add_version(db, dataset, latest.version + 1, body)
    db.commit()
    return version


def dataset_page(
    db: Session, dataset: m.Dataset, version: int | None, limit: int, offset: int
) -> tuple[list[Example], int]:
    versions = {v.version: v for v in versions_of(db, dataset.id)}
    chosen = versions.get(version if version is not None else max(versions))
    if chosen is None:
        raise not_found("Dataset version")
    return examples_page(db, chosen, limit, offset), chosen.example_count


def examples_page(db: Session, version: m.DatasetVersion, limit: int, offset: int) -> list[Example]:
    query = (
        select(m.DatasetExample)
        .where(m.DatasetExample.dataset_version_id == version.id)
        .order_by(m.DatasetExample.external_id)
    )
    return [to_example(row) for row in db.scalars(query.limit(limit).offset(offset))]


# --- Prompts -----------------------------------------------------------------------------


def prompt_versions(db: Session, template_id: uuid.UUID) -> list[m.PromptVersion]:
    query = select(m.PromptVersion).where(m.PromptVersion.template_id == template_id)
    return list(db.scalars(query.order_by(m.PromptVersion.version.desc())))


def latest_prompt_versions(
    db: Session, template_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, m.PromptVersion]:
    version = m.PromptVersion
    query = (
        select(version)
        .ext(distinct_on(version.template_id))
        .where(version.template_id.in_(template_ids))
        .order_by(version.template_id, version.version.desc())
    )
    return {row.template_id: row for row in db.scalars(query)}


def _new_prompt_version(
    template: m.PromptTemplate, number: int, content: str, note: str
) -> m.PromptVersion:
    return m.PromptVersion(
        project_id=template.project_id,
        template_id=template.id,
        version=number,
        content=content,
        variables=variables(content),
        content_hash=digest(content),
        note=note,
    )


def create_prompt(db: Session, project: m.Project, body: s.PromptIn) -> m.PromptTemplate:
    template = m.PromptTemplate(project_id=project.id, name=body.name, description=body.description)
    _add_named(db, template, "prompt")
    db.add(_new_prompt_version(template, 1, body.content, ""))
    db.commit()
    return template


def add_prompt_version(
    db: Session, template: m.PromptTemplate, content: str, note: str
) -> m.PromptVersion:
    db.execute(
        select(m.PromptTemplate.id).where(m.PromptTemplate.id == template.id).with_for_update()
    )
    number = prompt_versions(db, template.id)[0].version + 1
    version = _new_prompt_version(template, number, content, note)
    db.add(version)
    db.commit()
    return version


def get_prompt_version(db: Session, template: m.PromptTemplate, number: int) -> m.PromptVersion:
    version = db.scalar(
        select(m.PromptVersion).where(
            m.PromptVersion.template_id == template.id, m.PromptVersion.version == number
        )
    )
    if version is None:
        raise not_found("Prompt version")
    return version


def restore_prompt(db: Session, template: m.PromptTemplate, number: int) -> m.PromptVersion:
    """Adds a copy as the newest version. History is never rewritten."""
    old = get_prompt_version(db, template, number)
    return add_prompt_version(db, template, old.content, f"Restored from version {number}")


def render_prompt(version: m.PromptVersion, values: dict[str, Any]) -> str:
    try:
        return render(version.content, values)
    except PromptError as exc:
        raise invalid(str(exc)) from None


# --- Experiments -------------------------------------------------------------------------


def _freeze(body: s.ExperimentIn) -> ExperimentConfig:
    """Stores every default explicitly, so a later default cannot change this experiment."""
    specs = []
    for item in body.evaluators:
        try:
            evaluator = create(item.name, item.config)
        except ValidationError as exc:
            first = exc.errors(include_input=False, include_url=False)[0]
            where = ".".join(map(str, first["loc"]))
            raise invalid(f"{item.name}: {where}: {first['msg']}") from None
        except ValueError as exc:
            raise invalid(str(exc)) from None
        config = evaluator.model_dump(mode="json")
        specs.append(EvaluatorSpec(name=item.name, version=evaluator.version, config=config))
    return ExperimentConfig(
        target=body.target,
        evaluators=specs,
        retrieval=body.retrieval,
        source=body.source,
        notes=body.notes,
    )


def create_experiment(db: Session, project: m.Project, body: s.ExperimentIn) -> m.Experiment:
    version = db.get(m.DatasetVersion, body.dataset_version_id)
    if version is None or version.project_id != project.id:
        raise not_found("Dataset version")
    prompt_hash = None
    if body.prompt_version_id:
        prompt = db.get(m.PromptVersion, body.prompt_version_id)
        if prompt is None or prompt.project_id != project.id:
            raise not_found("Prompt version")
        prompt_hash = prompt.content_hash
    config = _freeze(body)
    names = {e.name for e in config.evaluators}
    needed = {c for e in examples_of(db, version.id) for c in e.criteria}
    if needed - names:
        raise invalid(f"The dataset also needs: {', '.join(sorted(needed - names))}")
    frozen = config.model_dump(mode="json")
    experiment = m.Experiment(
        project_id=project.id,
        name=body.name,
        dataset_version_id=version.id,
        prompt_version_id=body.prompt_version_id,
        config=frozen,
        config_hash=digest([frozen, version.content_hash, prompt_hash]),
    )
    db.add(experiment)
    kinds = available()
    db.execute(
        pg_insert(m.EvaluatorDefinition)
        .values(
            [
                {
                    "id": uuid.uuid4(),
                    "project_id": project.id,
                    "name": spec.name,
                    "version": spec.version,
                    "category": kinds[spec.name].category,
                    "config": spec.config,
                }
                for spec in sorted(config.evaluators, key=lambda e: e.name)
            ]
        )
        .on_conflict_do_nothing(index_elements=["project_id", "name", "version"])
    )
    db.commit()
    return experiment


def start_run(db: Session, experiment: m.Experiment, body: s.RunIn) -> tuple[m.EvaluationJob, bool]:
    """Creates a run and its queued job. Returns (job, created)."""
    key = f"{experiment.id}:{body.idempotency_key or uuid.uuid4().hex}"
    db.execute(select(m.Experiment.id).where(m.Experiment.id == experiment.id).with_for_update())
    known = select(m.EvaluationJob).where(
        m.EvaluationJob.project_id == experiment.project_id, m.EvaluationJob.idempotency_key == key
    )
    if existing := db.scalar(known):
        return existing, False
    examples = {e.external_id: e for e in examples_of(db, experiment.dataset_version_id)}
    recorded = experiment.config["target"]["kind"] == "recorded"
    outputs = body.outputs or {}
    if recorded and outputs.keys() != examples.keys():
        missing, extra = examples.keys() - outputs.keys(), outputs.keys() - examples.keys()
        problem = f"{len(missing)} examples have no output and {len(extra)} outputs are unknown"
        raise invalid(f"Outputs must match the dataset: {problem}")
    if not recorded and body.outputs is not None:
        raise invalid("Outputs can only be uploaded for recorded targets")
    count = select(func.max(m.ExperimentRun.run_number)).where(
        m.ExperimentRun.experiment_id == experiment.id
    )
    run = m.ExperimentRun(
        project_id=experiment.project_id,
        experiment_id=experiment.id,
        run_number=(db.scalar(count) or 0) + 1,
    )
    db.add(run)
    db.flush()
    for external_id, output in outputs.items():
        save_output(db, run, examples[external_id].id, output.model_dump(mode="json"))
    job = m.EvaluationJob(
        project_id=experiment.project_id,
        experiment_run_id=run.id,
        idempotency_key=key,
        total_items=len(examples),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job, True


def latest_runs(db: Session, experiment_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, s.RunOut]:
    rows = db.execute(
        select(m.ExperimentRun, m.EvaluationJob)
        .ext(distinct_on(m.ExperimentRun.experiment_id))
        .join(m.EvaluationJob, m.EvaluationJob.experiment_run_id == m.ExperimentRun.id)
        .where(m.ExperimentRun.experiment_id.in_(experiment_ids))
        .order_by(m.ExperimentRun.experiment_id, m.ExperimentRun.run_number.desc())
    )
    return {run.experiment_id: _run_out(run, job) for run, job in rows}


def _run_out(run: m.ExperimentRun, job: m.EvaluationJob) -> s.RunOut:
    return s.RunOut(
        id=run.id,
        run_number=run.run_number,
        created_at=run.created_at,
        job=s.JobOut.model_validate(job),
    )


def experiment_detail(db: Session, experiment: m.Experiment) -> s.ExperimentDetail:
    version = db.get_one(m.DatasetVersion, experiment.dataset_version_id)
    prompt = (
        db.get_one(m.PromptVersion, experiment.prompt_version_id)
        if experiment.prompt_version_id
        else None
    )
    return s.ExperimentDetail(
        **s.ExperimentOut.model_validate(experiment).model_dump(),
        dataset_id=version.dataset_id,
        dataset_name=db.get_one(m.Dataset, version.dataset_id).name,
        dataset_version=version.version,
        prompt_id=prompt and prompt.template_id,
        prompt_name=prompt and db.get_one(m.PromptTemplate, prompt.template_id).name,
        prompt_version=prompt and prompt.version,
        runs=runs_of(db, experiment),
    )


def runs_of(db: Session, experiment: m.Experiment) -> list[s.RunOut]:
    rows = db.execute(
        select(m.ExperimentRun, m.EvaluationJob)
        .join(m.EvaluationJob, m.EvaluationJob.experiment_run_id == m.ExperimentRun.id)
        .where(m.ExperimentRun.experiment_id == experiment.id)
        .order_by(m.ExperimentRun.run_number.desc())
    )
    return [_run_out(run, job) for run, job in rows]


def cancel_job(db: Session, job: m.EvaluationJob) -> m.EvaluationJob:
    """A queued job stops at once. A running one stops after the examples in progress."""
    db.refresh(job, with_for_update=True)
    if JobStatus(job.status).is_terminal:
        raise ApiError(409, "already_finished", f"The job is already {job.status}")
    job.cancel_requested = True
    if job.status == JobStatus.QUEUED.value:
        job.status, job.finished_at = JobStatus.CANCELLED.value, datetime.now(UTC)
    db.commit()
    return job


def results_page(
    db: Session, job: m.EvaluationJob, outcome: str | None, limit: int, offset: int
) -> tuple[list[s.ResultOut], int]:
    result = m.EvaluationResultRow
    where = [result.experiment_run_id == job.experiment_run_id]
    if outcome:
        where.append(result.outcome == outcome)
    total = db.scalar(select(func.count()).select_from(result).where(*where)) or 0
    rows = db.execute(
        select(result, m.DatasetExample.external_id)
        .join(m.DatasetExample, m.DatasetExample.id == result.example_id)
        .where(*where)
        .order_by(m.DatasetExample.external_id, result.evaluator)
        .limit(limit)
        .offset(offset)
    )
    return [_result_out(row, external_id) for row, external_id in rows], total


def _result_out(row: m.EvaluationResultRow, external_id: str) -> s.ResultOut:
    fields = set(s.ResultOut.model_fields) - {"example_id"}
    return s.ResultOut(example_id=external_id, **{f: getattr(row, f) for f in fields})


def cases_page(
    db: Session, job: m.EvaluationJob, outcome: str | None, limit: int, offset: int
) -> tuple[list[s.CaseOut], int]:
    """Cases by example id. With an outcome, those where any evaluator had it."""
    result, output, example = m.EvaluationResultRow, m.RunOutput, m.DatasetExample
    where = [output.experiment_run_id == job.experiment_run_id]
    if outcome:
        where.append(
            exists().where(
                result.experiment_run_id == output.experiment_run_id,
                result.example_id == output.example_id,
                result.outcome == outcome,
            )
        )
    total = db.scalar(select(func.count()).select_from(output).where(*where)) or 0
    page = db.execute(
        select(output, example)
        .join(example, example.id == output.example_id)
        .where(*where)
        .order_by(example.external_id)
        .limit(limit)
        .offset(offset)
    ).all()
    found: dict[uuid.UUID, list[m.EvaluationResultRow]] = defaultdict(list)
    for row in db.scalars(
        select(result)
        .where(
            result.experiment_run_id == job.experiment_run_id,
            result.example_id.in_([o.example_id for o, _ in page]),
        )
        .order_by(result.evaluator)
    ):
        found[row.example_id].append(row)
    shown = set(s.CaseOut.model_fields) - {"example_id", "query", "category", "results"}
    cases = []
    for saved, source in page:
        values = output_values(saved)
        cases.append(
            s.CaseOut(
                example_id=source.external_id,
                query=source.input["query"],
                category=source.category,
                results=[_result_out(r, source.external_id) for r in found[source.id]],
                **{name: values[name] for name in shown},
            )
        )
    return cases, total


def compare_runs(
    db: Session,
    baseline: m.ExperimentRun,
    candidate: m.ExperimentRun,
    thresholds: dict[str, float],
    save: bool = True,
) -> s.CompareOut:
    try:
        limits = EvaluationConfig(dataset="-", thresholds=thresholds).thresholds
    except ValidationError as exc:
        raise invalid(exc.errors(include_input=False)[0]["msg"]) from None
    finished = (JobStatus.COMPLETED.value, JobStatus.PARTIALLY_COMPLETED.value)
    for run in (baseline, candidate):
        status = db.scalar(
            select(m.EvaluationJob.status).where(m.EvaluationJob.experiment_run_id == run.id)
        )
        if status not in finished:
            raise ApiError(409, "run_not_finished", f"Run {run.id} is {status}, not finished")
    try:
        comparison = compare(load_run(db, baseline), load_run(db, candidate))
    except IncompatibleRuns as exc:
        raise ApiError(409, "incompatible_runs", str(exc)) from None
    gates = check_gates(limits, comparison.candidate_summary, comparison)
    counts = {c.value: comparison.count(c) for c in Change}
    report = m.RegressionReport(
        project_id=candidate.project_id,
        baseline_run_id=baseline.id,
        candidate_run_id=candidate.id,
        passed=all(g.passed for g in gates),
        gates={"results": [g.model_dump() for g in gates]},
        summary={
            "counts": counts,
            "lost_measurements": comparison.lost_measurements,
            "baseline_name": comparison.baseline.name,
            "candidate_name": comparison.candidate.name,
            "baseline": comparison.baseline_summary.model_dump(),
            "candidate": comparison.candidate_summary.model_dump(),
        },
    )
    if save:
        db.add(report)
        db.commit()
    return s.CompareOut(
        report_id=report.id if save else None,
        passed=report.passed,
        counts=counts,
        lost_measurements=comparison.lost_measurements,
        gates=gates,
        comparison=comparison,
    )


def saved_comparison(db: Session, report: m.RegressionReport) -> s.CompareOut:
    """Rebuilt from the stored results, which never change once a run has finished.

    The gates are the stored ones: they record the decision that was made at the time.
    """
    baseline = load_run(db, db.get_one(m.ExperimentRun, report.baseline_run_id))
    comparison = compare(
        baseline, load_run(db, db.get_one(m.ExperimentRun, report.candidate_run_id))
    )
    return s.CompareOut(
        report_id=report.id,
        passed=report.passed,
        counts=report.summary["counts"],
        lost_measurements=report.summary["lost_measurements"],
        gates=report.gates["results"],
        comparison=comparison,
    )


def render_report(db: Session, report: m.RegressionReport, format_: str) -> str:
    saved = saved_comparison(db, report)
    render = {"json": to_json, "html": to_html, "junit": to_junit, "markdown": to_markdown}
    return render[format_](saved.comparison, saved.gates)


def list_evaluators(db: Session, project: m.Project | None) -> list[s.EvaluatorOut]:
    used: dict[tuple[str, str], datetime] = {}
    if project:
        rows = select(m.EvaluatorDefinition).where(m.EvaluatorDefinition.project_id == project.id)
        used = {(row.name, row.version): row.created_at for row in db.scalars(rows)}
    return [
        s.EvaluatorOut(
            name=name,
            version=kind.version,
            category=kind.category,
            description=(kind.__doc__ or name.replace("_", " ").capitalize()).strip(),
            config_schema=kind.model_json_schema(),
            calls_model=kind.category == "judge" or "model" in kind.model_fields,
            first_used_at=used.get((name, kind.version)),
        )
        for name, kind in available().items()
    ]
