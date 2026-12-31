"""Aggregates for the dashboard, computed from traces, spans and evaluation results.

Percentiles use ``percentile_disc``, the nearest-rank method, as in ``traceproof_core.runs``.
Sums of tokens and cost cover known values only and come with a count of the unknown ones.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Executable, Integer, Subquery, cast, func, literal, select, union_all
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session

from traceproof_api import analytics_schemas as a
from traceproof_core.evaluation import Outcome
from traceproof_database import models as m

TOP = 20
MODEL_CALLS = ("llm", "embedding")


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime

    @property
    def bucket(self) -> str:
        return "hour" if self.end - self.start <= timedelta(days=3) else "day"


def _percentile(q: float, column: Any) -> Any:
    return func.percentile_disc(q).within_group(column)


def _errors(model: Any) -> Any:
    return func.count().filter(model.status == "error")


def _in_window(model: Any, project_id: uuid.UUID, w: Window) -> tuple[Any, ...]:
    return model.project_id == project_id, model.started_at >= w.start, model.started_at < w.end


def _bucket(w: Window, column: Any) -> Any:
    return func.date_trunc(w.bucket, column, "UTC").label("bucket")


def _rows(db: Session, query: Executable) -> list[dict[str, Any]]:
    return [dict(row) for row in db.execute(query).mappings()]


def overview(db: Session, project_id: uuid.UUID, w: Window) -> a.Overview:
    t = m.Trace
    where = _in_window(t, project_id, w)
    totals = _rows(
        db,
        select(
            func.count().label("requests"),
            _errors(t).label("errors"),
            func.avg(t.latency_ms).label("latency_mean_ms"),
            _percentile(0.5, t.latency_ms).label("latency_p50_ms"),
            _percentile(0.95, t.latency_ms).label("latency_p95_ms"),
            _percentile(0.99, t.latency_ms).label("latency_p99_ms"),
            func.coalesce(func.sum(t.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(t.output_tokens), 0).label("output_tokens"),
            func.count()
            .filter(t.input_tokens.is_(None) | t.output_tokens.is_(None))
            .label("tokens_unknown"),
            func.coalesce(func.sum(t.estimated_cost_usd), 0).label("estimated_cost_usd"),
            func.count().filter(t.estimated_cost_usd.is_(None)).label("cost_unknown"),
        ).where(*where),
    )[0]
    ttft = _rows(
        db,
        select(
            _percentile(0.5, m.Span.time_to_first_token_ms).label("ttft_p50_ms"),
            _percentile(0.95, m.Span.time_to_first_token_ms).label("ttft_p95_ms"),
        ).where(*_in_window(m.Span, project_id, w), m.Span.kind == "llm"),
    )[0]
    result = m.EvaluationResultRow
    passed, failed = db.execute(
        select(
            func.count().filter(result.outcome == Outcome.PASSED.value),
            func.count().filter(result.outcome == Outcome.FAILED.value),
        ).where(
            result.project_id == project_id,
            result.created_at >= w.start,
            result.created_at < w.end,
        )
    ).one()
    bucket = _bucket(w, t.started_at)
    series = _rows(
        db,
        select(
            bucket,
            func.count().label("requests"),
            _errors(t).label("errors"),
            _percentile(0.95, t.latency_ms).label("latency_p95_ms"),
        )
        .where(*where)
        .group_by(bucket)
        .order_by(bucket),
    )
    return a.Overview(
        bucket=w.bucket,
        **totals,
        **ttft,
        evaluations_passed=passed,
        evaluations_failed=failed,
        series=series,
    )


def latency(db: Session, project_id: uuid.UUID, w: Window) -> a.Latency:
    t, span = m.Trace, m.Span
    bucket = _bucket(w, t.started_at)
    series = _rows(
        db,
        select(
            bucket,
            _percentile(0.5, t.latency_ms).label("p50_ms"),
            _percentile(0.95, t.latency_ms).label("p95_ms"),
            _percentile(0.99, t.latency_ms).label("p99_ms"),
        )
        .where(*_in_window(t, project_id, w))
        .group_by(bucket)
        .order_by(bucket),
    )
    p95 = _percentile(0.95, span.latency_ms).label("p95_ms")
    steps = _rows(
        db,
        select(
            span.kind,
            span.name,
            func.count().label("calls"),
            _errors(span).label("errors"),
            _percentile(0.5, span.latency_ms).label("p50_ms"),
            p95,
        )
        .where(*_in_window(span, project_id, w))
        .group_by(span.kind, span.name)
        .order_by(p95.desc(), span.name)
        .limit(TOP),
    )
    return a.Latency(bucket=w.bucket, series=series, steps=steps)


def _usage(project_id: uuid.UUID, w: Window) -> Subquery:
    """Model calls from stored spans plus the hourly totals of those already deleted.

    Retention moves a call from one source to the other in one transaction, so none is
    missing and none is counted twice.
    """
    span, old = m.Span, m.UsageMetric
    output = func.coalesce(span.output_tokens, 0)
    unknown = span.input_tokens.is_(None) | (
        span.output_tokens.is_(None) & (span.kind != "embedding")
    )
    live = select(
        span.started_at.label("at"),
        func.coalesce(span.provider, "unknown").label("provider"),
        func.coalesce(span.model, "unknown").label("model"),
        literal(1).label("requests"),
        cast(span.status == "error", Integer).label("errors"),
        func.coalesce(span.input_tokens, 0).label("input_tokens"),
        output.label("output_tokens"),
        cast(unknown, Integer).label("tokens_unknown"),
        func.coalesce(span.estimated_cost_usd, 0).label("cost"),
        cast(span.estimated_cost_usd.is_(None), Integer).label("cost_unknown"),
    ).where(*_in_window(span, project_id, w), span.kind.in_(MODEL_CALLS))
    deleted = select(
        old.bucket,
        old.provider,
        old.model,
        old.requests,
        old.errors,
        old.input_tokens,
        old.output_tokens,
        old.tokens_unknown,
        old.estimated_cost_usd,
        old.cost_unknown,
    ).where(old.project_id == project_id, old.bucket >= w.start, old.bucket < w.end)
    return union_all(live, deleted).subquery("usage")


def cost(db: Session, project_id: uuid.UUID, w: Window) -> a.Cost:
    usage = _usage(project_id, w)
    columns = ("requests", "errors", "input_tokens", "output_tokens", "tokens_unknown")
    sums = [
        *(func.sum(usage.c[c]).label(c) for c in columns),
        func.sum(usage.c.cost).label("estimated_cost_usd"),
        func.sum(usage.c.cost_unknown).label("cost_unknown"),
    ]
    key = (usage.c.provider, usage.c.model)
    models = _rows(
        db,
        select(*key, *sums).group_by(*key).order_by(func.sum(usage.c.cost).desc(), *key),
    )
    bucket = _bucket(w, usage.c.at)
    series = _rows(
        db,
        select(bucket, *key, func.sum(usage.c.cost).label("estimated_cost_usd"))
        .group_by(bucket, *key)
        .order_by(bucket, *key),
    )
    span = m.Span
    # Percentiles cannot be rebuilt from totals, so these cover stored spans only.
    speeds = {
        (row["provider"], row["model"]): row
        for row in _rows(
            db,
            select(
                func.coalesce(span.provider, "unknown").label("provider"),
                func.coalesce(span.model, "unknown").label("model"),
                _percentile(0.5, span.latency_ms).label("latency_p50_ms"),
                _percentile(0.95, span.latency_ms).label("latency_p95_ms"),
                _percentile(0.5, span.time_to_first_token_ms).label("ttft_p50_ms"),
            )
            .where(*_in_window(span, project_id, w), span.kind.in_(MODEL_CALLS))
            .group_by("provider", "model"),
        )
    }
    return a.Cost(
        bucket=w.bucket,
        models=[row | speeds.get((row["provider"], row["model"]), {}) for row in models],
        series=series,
    )


def quality(db: Session, project_id: uuid.UUID, w: Window) -> a.Quality:
    result, note = m.EvaluationResultRow, m.HumanFeedback
    where = (
        result.project_id == project_id,
        result.created_at >= w.start,
        result.created_at < w.end,
    )
    counts = [
        func.count().filter(result.outcome == outcome.value).label(label)
        for outcome, label in (
            (Outcome.PASSED, "passed"),
            (Outcome.FAILED, "failed"),
            (Outcome.UNAVAILABLE, "unavailable"),
            (Outcome.ERROR, "errors"),
        )
    ]
    evaluators = _rows(
        db,
        select(result.evaluator, *counts, func.avg(result.score).label("mean_score"))
        .where(*where)
        .group_by(result.evaluator)
        .order_by(result.evaluator),
    )
    bucket = _bucket(w, result.created_at)
    series = _rows(db, select(bucket, *counts[:2]).where(*where).group_by(bucket).order_by(bucket))
    feedback = _rows(
        db,
        select(note.label, func.count().label("count"), func.avg(note.score).label("mean_score"))
        .where(note.project_id == project_id, note.created_at >= w.start, note.created_at < w.end)
        .group_by(note.label)
        .order_by(func.count().desc(), note.label),
    )
    return a.Quality(bucket=w.bucket, evaluators=evaluators, series=series, feedback=feedback)


def failures(db: Session, project_id: uuid.UUID, w: Window) -> a.Failures:
    span = m.Span
    where = _in_window(span, project_id, w)
    kind = func.coalesce(span.error_type, "unknown").label("error_type")
    # The newest trace of each group, so that every row leads to an example.
    latest = func.array_agg(aggregate_order_by(span.trace_id, span.started_at.desc()))[1]
    errors = _rows(
        db,
        select(
            kind,
            span.name,
            span.kind,
            func.count().label("count"),
            func.max(span.started_at).label("last_seen"),
            latest.label("trace_id"),
        )
        .where(*where, span.status == "error")
        .group_by(kind, span.name, span.kind)
        .order_by(func.count().desc(), span.name)
        .limit(TOP),
    )
    tools = _rows(
        db,
        select(
            span.name,
            func.count().label("calls"),
            _errors(span).label("errors"),
            _percentile(0.95, span.latency_ms).label("p95_ms"),
        )
        .where(*where, span.kind == "tool")
        .group_by(span.name)
        .order_by(func.count().desc(), span.name)
        .limit(TOP),
    )
    return a.Failures(errors=errors, tools=tools)
