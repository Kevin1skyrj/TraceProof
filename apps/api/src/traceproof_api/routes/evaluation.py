from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Form, Query, Request, Response, UploadFile
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from traceproof_api import evaluation_schemas as s
from traceproof_api.deps import Caller, Db, Principal, SelectedProject, require_project
from traceproof_api.errors import ApiError, not_found
from traceproof_api.schemas import Name, Page
from traceproof_api.services import evaluation as service
from traceproof_core.datasets import DatasetError, parse_jsonl
from traceproof_core.evaluation import JobStatus, Outcome
from traceproof_database import models as m

datasets = APIRouter(prefix="/datasets", tags=["Datasets"])
prompts = APIRouter(prefix="/prompts", tags=["Prompts"])
experiments = APIRouter(prefix="/experiments", tags=["Experiments"])
evaluations = APIRouter(prefix="/evaluations", tags=["Evaluations"])
other = APIRouter(tags=["Evaluations"])

Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]


def owned[T: m.ProjectOwned](
    db: Session,
    caller: Principal,
    model: type[T],
    row_id: uuid.UUID,
    what: str,
    role: str = "viewer",
) -> T:
    """Loads a row and checks access to its project. Both failures look the same."""
    row = db.get(model, row_id)
    if row is None:
        raise not_found(what)
    try:
        require_project(db, caller, row.project_id, role)
    except ApiError as exc:
        raise (not_found(what) if exc.status == 404 else exc) from None
    return row


def writable(db: Session, caller: Principal, project_id: uuid.UUID | None) -> m.Project:
    chosen = project_id or caller.api_key_project_id
    if chosen is None:
        raise ApiError(422, "project_required", "Set project_id")
    return require_project(db, caller, chosen, "member")


def listing[T: m.ProjectOwned](
    db: Session, model: type[T], project: m.Project, limit: int, offset: int
) -> tuple[list[T], int]:
    where = model.project_id == project.id
    total = db.scalar(select(func.count()).select_from(model).where(where)) or 0
    query = select(model).where(where).order_by(model.created_at.desc(), model.id)
    return list(db.scalars(query.limit(limit).offset(offset))), total


# --- Datasets ----------------------------------------------------------------------------


def dataset_out(db: Session, dataset: m.Dataset) -> s.DatasetOut:
    versions = [s.DatasetVersionOut.model_validate(v) for v in service.versions_of(db, dataset.id)]
    fields = ("id", "project_id", "name", "description", "created_at")
    return s.DatasetOut(**{f: getattr(dataset, f) for f in fields}, versions=versions)


@datasets.post("", status_code=201)
def create_dataset(body: s.DatasetIn, db: Db, caller: Caller) -> s.DatasetOut:
    project = writable(db, caller, body.project_id)
    return dataset_out(db, service.create_dataset(db, project, body.name, body.description, body))


@datasets.post("/import", status_code=201)
def import_dataset(
    file: UploadFile,
    name: Annotated[Name, Form()],
    db: Db,
    caller: Caller,
    project_id: Annotated[uuid.UUID | None, Form()] = None,
    description: Annotated[str, Form(max_length=2_000)] = "",
) -> s.DatasetOut:
    """Imports a JSONL file. The filename and content type are ignored."""
    project = writable(db, caller, project_id)
    try:
        examples = parse_jsonl(file.file.read().decode("utf-8"))
        body = s.DatasetVersionIn(examples=[e.model_dump() for e in examples])
    except UnicodeDecodeError:
        raise service.invalid("The file is not UTF-8 text") from None
    except (DatasetError, ValidationError) as exc:
        raise service.invalid(str(exc)) from None
    dataset = service.create_dataset(db, project, name, description.replace("\x00", ""), body)
    return dataset_out(db, dataset)


@datasets.get("")
def list_datasets(
    db: Db, project: SelectedProject, limit: Limit = 50, offset: Offset = 0
) -> Page[s.DatasetOut]:
    rows, total = listing(db, m.Dataset, project, limit, offset)
    return Page(items=[dataset_out(db, row) for row in rows], total=total)


@datasets.get("/{dataset_id}")
def get_dataset(
    dataset_id: uuid.UUID,
    db: Db,
    caller: Caller,
    version: Annotated[int | None, Query(ge=1, le=2**31 - 1)] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> s.DatasetDetail:
    """Shows the newest version unless another one is chosen."""
    dataset = owned(db, caller, m.Dataset, dataset_id, "Dataset")
    examples, total = service.dataset_page(db, dataset, version, limit, offset)
    return s.DatasetDetail(**dataset_out(db, dataset).model_dump(), examples=examples, total=total)


@datasets.post("/{dataset_id}/versions", status_code=201, response_model=s.DatasetVersionOut)
def add_dataset_version(
    dataset_id: uuid.UUID, body: s.DatasetVersionIn, db: Db, caller: Caller
) -> m.DatasetVersion:
    dataset = owned(db, caller, m.Dataset, dataset_id, "Dataset", "member")
    return service.add_dataset_version(db, dataset, body)


# --- Prompts -----------------------------------------------------------------------------


def prompt_out(db: Session, prompt: m.PromptTemplate) -> s.PromptOut:
    latest = s.PromptVersionOut.model_validate(service.prompt_versions(db, prompt.id)[0])
    fields = ("id", "project_id", "name", "description", "created_at")
    return s.PromptOut(**{f: getattr(prompt, f) for f in fields}, latest=latest)


@prompts.post("", status_code=201)
def create_prompt(body: s.PromptIn, db: Db, caller: Caller) -> s.PromptOut:
    project = writable(db, caller, body.project_id)
    return prompt_out(db, service.create_prompt(db, project, body))


@prompts.get("")
def list_prompts(
    db: Db, project: SelectedProject, limit: Limit = 50, offset: Offset = 0
) -> Page[s.PromptOut]:
    rows, total = listing(db, m.PromptTemplate, project, limit, offset)
    return Page(items=[prompt_out(db, row) for row in rows], total=total)


@prompts.get("/{prompt_id}/versions", response_model=list[s.PromptVersionOut])
def list_prompt_versions(prompt_id: uuid.UUID, db: Db, caller: Caller) -> list[m.PromptVersion]:
    prompt = owned(db, caller, m.PromptTemplate, prompt_id, "Prompt")
    return service.prompt_versions(db, prompt.id)


@prompts.post("/{prompt_id}/versions", status_code=201, response_model=s.PromptVersionOut)
def add_prompt_version(
    prompt_id: uuid.UUID, body: s.PromptVersionIn, db: Db, caller: Caller
) -> m.PromptVersion:
    prompt = owned(db, caller, m.PromptTemplate, prompt_id, "Prompt", "member")
    return service.add_prompt_version(db, prompt, body.content, body.note)


VersionNumber = Annotated[int, Query(ge=1, le=2**31 - 1)]


@prompts.post("/{prompt_id}/restore", status_code=201, response_model=s.PromptVersionOut)
def restore_prompt(
    prompt_id: uuid.UUID, version: VersionNumber, db: Db, caller: Caller
) -> m.PromptVersion:
    prompt = owned(db, caller, m.PromptTemplate, prompt_id, "Prompt", "member")
    return service.restore_prompt(db, prompt, version)


@prompts.post("/{prompt_id}/render")
def render_prompt(
    prompt_id: uuid.UUID, version: VersionNumber, body: s.RenderIn, db: Db, caller: Caller
) -> s.RenderOut:
    prompt = owned(db, caller, m.PromptTemplate, prompt_id, "Prompt")
    chosen = service.get_prompt_version(db, prompt, version)
    return s.RenderOut(text=service.render_prompt(chosen, body.variables))


# --- Experiments -------------------------------------------------------------------------


@experiments.post("", status_code=201, response_model=s.ExperimentOut)
def create_experiment(body: s.ExperimentIn, db: Db, caller: Caller) -> m.Experiment:
    return service.create_experiment(db, writable(db, caller, body.project_id), body)


@experiments.get("", response_model=Page[s.ExperimentOut])
def list_experiments(
    db: Db, project: SelectedProject, limit: Limit = 50, offset: Offset = 0
) -> dict[str, Any]:
    rows, total = listing(db, m.Experiment, project, limit, offset)
    return {"items": rows, "total": total}


@experiments.post("/compare")
def compare_runs(body: s.CompareIn, db: Db, caller: Caller) -> s.CompareOut:
    baseline = owned(db, caller, m.ExperimentRun, body.baseline_run_id, "Run", "member")
    candidate = owned(db, caller, m.ExperimentRun, body.candidate_run_id, "Run", "member")
    if baseline.project_id != candidate.project_id:
        raise not_found("Run")
    return service.compare_runs(db, baseline, candidate, body.thresholds)


@experiments.get("/{experiment_id}")
def get_experiment(experiment_id: uuid.UUID, db: Db, caller: Caller) -> s.ExperimentDetail:
    experiment = owned(db, caller, m.Experiment, experiment_id, "Experiment")
    base = s.ExperimentOut.model_validate(experiment).model_dump()
    return s.ExperimentDetail(**base, runs=service.runs_of(db, experiment))


def _start(
    db: Session,
    caller: Principal,
    request: Request,
    response: Response,
    experiment_id: uuid.UUID,
    body: s.RunIn,
) -> m.EvaluationJob:
    experiment = owned(db, caller, m.Experiment, experiment_id, "Experiment", "member")
    job, created = service.start_run(db, experiment, body)
    if created:
        request.app.state.dispatcher.send(job.id)
    else:
        response.status_code = 200
    return job


@experiments.post("/{experiment_id}/run", status_code=202, response_model=s.JobOut)
def run_experiment(
    experiment_id: uuid.UUID,
    body: s.RunIn,
    db: Db,
    caller: Caller,
    request: Request,
    response: Response,
) -> m.EvaluationJob:
    """Queues a run and returns at once. Poll GET /evaluations/{id} for progress."""
    return _start(db, caller, request, response, experiment_id, body)


# --- Evaluations -------------------------------------------------------------------------


@evaluations.post("", status_code=202, response_model=s.JobOut)
def create_evaluation(
    body: s.EvaluationIn, db: Db, caller: Caller, request: Request, response: Response
) -> m.EvaluationJob:
    return _start(db, caller, request, response, body.experiment_id, body)


@evaluations.get("", response_model=Page[s.JobOut])
def list_evaluations(
    db: Db,
    project: SelectedProject,
    status: JobStatus | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    where = [m.EvaluationJob.project_id == project.id]
    if status:
        where.append(m.EvaluationJob.status == status.value)
    total = db.scalar(select(func.count()).select_from(m.EvaluationJob).where(*where))
    order = (m.EvaluationJob.created_at.desc(), m.EvaluationJob.id)
    query = select(m.EvaluationJob).where(*where).order_by(*order).limit(limit).offset(offset)
    return {"items": list(db.scalars(query)), "total": total}


@evaluations.get("/{job_id}")
def get_evaluation(
    job_id: uuid.UUID,
    db: Db,
    caller: Caller,
    outcome: Outcome | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> s.EvaluationDetail:
    job = owned(db, caller, m.EvaluationJob, job_id, "Evaluation")
    chosen = outcome.value if outcome else None
    results, total = service.results_page(db, job, chosen, limit, offset)
    base = s.JobOut.model_validate(job).model_dump()
    return s.EvaluationDetail(**base, results=results, total_results=total)


@evaluations.post("/{job_id}/cancel", response_model=s.JobOut)
def cancel_evaluation(job_id: uuid.UUID, db: Db, caller: Caller) -> m.EvaluationJob:
    return service.cancel_job(
        db, owned(db, caller, m.EvaluationJob, job_id, "Evaluation", "member")
    )


@other.get("/evaluators")
def list_evaluators(_: Caller) -> list[s.EvaluatorOut]:
    return service.list_evaluators()


@other.get("/regression-reports", response_model=Page[s.ReportOut])
def list_reports(
    db: Db, project: SelectedProject, limit: Limit = 50, offset: Offset = 0
) -> dict[str, Any]:
    rows, total = listing(db, m.RegressionReport, project, limit, offset)
    return {"items": rows, "total": total}
