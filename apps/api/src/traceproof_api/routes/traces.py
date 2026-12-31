from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query
from pydantic import AwareDatetime

from traceproof_api import schemas as s
from traceproof_api.deps import Caller, Db, SelectedProject, require_project
from traceproof_api.errors import ApiError, not_found
from traceproof_api.services import traces as service
from traceproof_api.services import workspaces
from traceproof_api.workspace_schemas import TraceEvaluation
from traceproof_database import models as m
from traceproof_observability.metrics import TRACES_INGESTED

router = APIRouter(prefix="/traces", tags=["Tracing"])
Sort = Literal["-started_at", "started_at", "-latency_ms", "latency_ms"]


@router.post("", status_code=201)
def ingest_trace(body: s.TraceIn, db: Db, caller: Caller, project: SelectedProject) -> s.IngestOut:
    require_project(db, caller, project.id, "member")
    accepted, duplicates = service.ingest(db, project, [body])
    return s.IngestOut(accepted=accepted, duplicates=duplicates)


@router.post("/batch")
def ingest_batch(body: s.BatchIn, db: Db, caller: Caller, project: SelectedProject) -> s.IngestOut:
    """Stores every valid trace and lists the rejected ones. Resending is safe."""
    require_project(db, caller, project.id, "member")
    valid, rejected = service.parse_batch(body.traces)
    accepted, duplicates = service.ingest(db, project, valid)
    TRACES_INGESTED.labels("rejected").inc(len(rejected))
    return s.IngestOut(accepted=accepted, duplicates=duplicates, rejected=rejected)


@router.get("", response_model=s.CursorPage[s.TraceOut])
def list_traces(
    db: Db,
    project: SelectedProject,
    sort: Sort = "-started_at",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: Annotated[str | None, Query(max_length=500)] = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status: s.Status | None = None,
    session_id: uuid.UUID | None = None,
    user_id: Annotated[str | None, Query(max_length=200)] = None,
    tag: Annotated[str | None, Query(max_length=100)] = None,
    started_after: AwareDatetime | None = None,
    started_before: AwareDatetime | None = None,
    min_latency_ms: Annotated[float | None, Query(ge=0)] = None,
) -> dict[str, object]:
    if any("\x00" in value for value in (q, user_id, tag) if value):
        raise ApiError(422, "validation_error", "Filters cannot contain NUL characters")
    items, next_cursor = service.list_traces(
        db,
        project.id,
        sort=sort,
        limit=limit,
        cursor=cursor,
        q=q,
        status=status,
        session_id=session_id,
        user_id=user_id,
        tag=tag,
        started_after=started_after,
        started_before=started_before,
        min_latency_ms=min_latency_ms,
    )
    return {"items": items, "next_cursor": next_cursor}


def _visible_trace(trace_id: uuid.UUID, db: Db, caller: Caller) -> m.Trace:
    trace = db.get(m.Trace, trace_id)
    if trace is None:
        raise not_found("Trace")
    try:
        require_project(db, caller, trace.project_id)
    except ApiError as exc:
        raise (not_found("Trace") if exc.status == 404 else exc) from None
    return trace


@router.get("/{trace_id}", response_model=s.TraceDetail)
def get_trace(trace_id: uuid.UUID, db: Db, caller: Caller) -> m.Trace:
    return _visible_trace(trace_id, db, caller)


@router.get("/{trace_id}/spans", response_model=list[s.SpanOut])
def get_spans(trace_id: uuid.UUID, db: Db, caller: Caller) -> list[m.Span]:
    return service.list_spans(db, _visible_trace(trace_id, db, caller))


@router.get("/{trace_id}/evaluations", response_model=list[TraceEvaluation])
def get_trace_evaluations(trace_id: uuid.UUID, db: Db, caller: Caller) -> workspaces.Rows:
    return workspaces.trace_evaluations(db, _visible_trace(trace_id, db, caller))
