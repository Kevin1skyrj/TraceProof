"""Trace ingestion and queries."""

from __future__ import annotations

import base64
import json
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import ValidationError
from sqlalchemy import insert, select, tuple_
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from traceproof_api import schemas as s
from traceproof_api.errors import ApiError
from traceproof_core.pricing import estimate_cost, total_or_unknown
from traceproof_database import models as m
from traceproof_observability.metrics import TRACES_INGESTED

Prices = dict[tuple[str, str], m.Model]
SORTS = {"started_at": m.Trace.started_at, "latency_ms": m.Trace.latency_ms}


def parse_batch(items: list[dict[str, Any]]) -> tuple[list[s.TraceIn], list[s.RejectedTrace]]:
    """Validate each trace alone, so that one bad trace does not discard its batch."""
    valid, rejected = [], []
    for index, item in enumerate(items):
        try:
            valid.append(s.TraceIn.model_validate(item))
        except ValidationError as exc:
            first = exc.errors(include_input=False, include_url=False)[0]
            where = ".".join(map(str, first["loc"]))
            reason = f"{where}: {first['msg']}" if where else first["msg"]
            given = item.get("id")
            trace_id = given[:64] if isinstance(given, str) else None
            rejected.append(s.RejectedTrace(index=index, id=trace_id, reason=reason))
    return valid, rejected


def _latency_ms(start: datetime, end: datetime) -> float:
    return (end - start).total_seconds() * 1000


def _span_cost(span: s.SpanIn, prices: Prices) -> Decimal | None:
    """A cost reported by the application wins over an estimate from configured prices."""
    if span.estimated_cost_usd is not None:
        return span.estimated_cost_usd
    model = prices.get((span.provider or "", span.model or ""))
    if model is None:
        return None
    # Embedding calls produce no output tokens, and providers do not report any.
    output = 0 if span.kind == "embedding" else span.output_tokens
    return estimate_cost(
        span.input_tokens, output, model.input_usd_per_million, model.output_usd_per_million
    )


def _span_row(
    span: s.SpanIn, project_id: uuid.UUID, trace_id: uuid.UUID, root_id: str, known: set[str]
) -> dict[str, Any]:
    row = span.model_dump(exclude={"id", "parent_id"})
    parent = span.parent_id
    if parent is not None and parent not in known:
        # The parent outlived the trace and was never sent. Keep the span, and say so.
        row["attributes"] = {**span.attributes, "traceproof.missing_parent": parent}
        parent = root_id
    return row | {
        "id": uuid.uuid4(),
        "project_id": project_id,
        "trace_id": trace_id,
        "external_id": span.id,
        "parent_external_id": parent,
        "latency_ms": _latency_ms(span.started_at, span.ended_at),
    }


def ingest(db: Session, project: m.Project, traces: list[s.TraceIn]) -> tuple[int, int]:
    """Store traces with their spans in one transaction. Returns (accepted, duplicates).

    Resending is safe: a trace is either stored with all its spans or not at all, so a
    known trace id can be skipped. Rows are inserted in id order, so that two requests
    carrying the same traces cannot deadlock.
    """
    unique = {t.id: t for t in sorted(traces, key=lambda t: t.id)}
    if not unique:
        return 0, 0
    sessions = _upsert_sessions(db, project.id, list(unique.values()))
    prices: Prices = {
        (model.provider, model.name): model
        for model in db.scalars(select(m.Model).where(m.Model.workspace_id == project.workspace_id))
    }
    trace_rows, costs = [], {}
    for trace in unique.values():
        root = next(span for span in trace.spans if span.parent_id is None)
        costs[trace.id] = [_span_cost(span, prices) for span in trace.spans]
        calls = [
            (span, cost)
            for span, cost in zip(trace.spans, costs[trace.id], strict=True)
            if span.kind in ("llm", "embedding")
        ] or [(root, costs[trace.id][trace.spans.index(root)])]
        trace_rows.append(
            {
                "id": uuid.uuid4(),
                "project_id": project.id,
                "external_id": trace.id,
                "session_id": sessions.get(trace.session_id or ""),
                "user_identifier": trace.user_id,
                "name": root.name,
                "status": root.status,
                "started_at": root.started_at,
                "ended_at": root.ended_at,
                "latency_ms": _latency_ms(root.started_at, root.ended_at),
                "input": root.input,
                "output": root.output,
                "input_tokens": total_or_unknown(span.input_tokens for span, _ in calls),
                "output_tokens": total_or_unknown(
                    0 if span.kind == "embedding" else span.output_tokens for span, _ in calls
                ),
                "estimated_cost_usd": total_or_unknown(cost for _, cost in calls),
                "tags": trace.tags,
                "attributes": trace.metadata,
            }
        )
    stored = db.execute(
        pg_insert(m.Trace)
        .values(trace_rows)
        .on_conflict_do_nothing(index_elements=["project_id", "external_id"])
        .returning(m.Trace.external_id, m.Trace.id)
    ).all()
    span_rows = []
    for external_id, trace_id in stored:
        trace = unique[external_id]
        known = {span.id for span in trace.spans}
        root_id = next(span.id for span in trace.spans if span.parent_id is None)
        for span, cost in zip(trace.spans, costs[external_id], strict=True):
            row = _span_row(span, project.id, trace_id, root_id, known)
            span_rows.append(row | {"estimated_cost_usd": cost})
    if span_rows:
        db.execute(insert(m.Span), span_rows)
    db.commit()
    accepted, duplicates = len(stored), len(traces) - len(stored)
    TRACES_INGESTED.labels("accepted").inc(accepted)
    TRACES_INGESTED.labels("duplicate").inc(duplicates)
    return accepted, duplicates


def _upsert_sessions(
    db: Session, project_id: uuid.UUID, traces: list[s.TraceIn]
) -> dict[str, uuid.UUID]:
    users = {t.session_id: t.user_id for t in traces if t.session_id}
    if not users:
        return {}
    rows = [
        {
            "id": uuid.uuid4(),
            "project_id": project_id,
            "external_id": key,
            "user_identifier": users[key],
        }
        for key in sorted(users)
    ]
    db.execute(
        pg_insert(m.Session)
        .values(rows)
        .on_conflict_do_nothing(index_elements=["project_id", "external_id"])
    )
    found = db.execute(
        select(m.Session.external_id, m.Session.id).where(
            m.Session.project_id == project_id, m.Session.external_id.in_(users)
        )
    )
    return {external_id: session_id for external_id, session_id in found}


def _encode_cursor(sort: str, trace: m.Trace) -> str:
    value = trace.latency_ms if sort.endswith("latency_ms") else trace.started_at.isoformat()
    return base64.urlsafe_b64encode(json.dumps([sort, value, str(trace.id)]).encode()).decode()


def _decode_cursor(sort: str, cursor: str) -> tuple[Any, uuid.UUID]:
    try:
        cursor_sort, value, trace_id = json.loads(base64.urlsafe_b64decode(cursor))
        if cursor_sort != sort:
            raise ValueError("cursor belongs to another sort order")
        parsed = float(value) if sort.endswith("latency_ms") else datetime.fromisoformat(value)
        return parsed, uuid.UUID(trace_id)
    except (ValueError, TypeError, AttributeError):
        raise ApiError(400, "invalid_cursor", "The cursor is not valid for this query") from None


def list_traces(
    db: Session,
    project_id: uuid.UUID,
    *,
    sort: str,
    limit: int,
    cursor: str | None = None,
    q: str | None = None,
    status: str | None = None,
    session_id: uuid.UUID | None = None,
    user_id: str | None = None,
    tag: str | None = None,
    started_after: datetime | None = None,
    started_before: datetime | None = None,
    min_latency_ms: float | None = None,
) -> tuple[list[m.Trace], str | None]:
    """Keyset pagination: pages stay stable, and equally fast, while traces arrive."""
    query = select(m.Trace).where(m.Trace.project_id == project_id)
    if q:
        query = query.where(m.Trace.name.icontains(q, autoescape=True) | (m.Trace.external_id == q))
    if status:
        query = query.where(m.Trace.status == status)
    if session_id:
        query = query.where(m.Trace.session_id == session_id)
    if user_id:
        query = query.where(m.Trace.user_identifier == user_id)
    if tag:
        query = query.where(m.Trace.tags.contains([tag]))
    if started_after:
        query = query.where(m.Trace.started_at >= started_after)
    if started_before:
        query = query.where(m.Trace.started_at < started_before)
    if min_latency_ms is not None:
        query = query.where(m.Trace.latency_ms >= min_latency_ms)
    column = SORTS[sort.removeprefix("-")]
    descending = sort.startswith("-")
    if cursor:
        position, after = tuple_(column, m.Trace.id), tuple_(*_decode_cursor(sort, cursor))
        query = query.where(position < after if descending else position > after)
    if descending:
        query = query.order_by(column.desc(), m.Trace.id.desc())
    else:
        query = query.order_by(column, m.Trace.id)
    rows = list(db.scalars(query.limit(limit + 1)))
    page = rows[:limit]
    return page, _encode_cursor(sort, page[-1]) if len(rows) > limit else None


def list_spans(db: Session, trace: m.Trace) -> list[m.Span]:
    query = select(m.Span).where(m.Span.trace_id == trace.id)
    return list(db.scalars(query.order_by(m.Span.started_at, m.Span.external_id)))
