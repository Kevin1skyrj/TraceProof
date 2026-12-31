"""Workspace settings, members, prices, provider limits, sessions and feedback."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from traceproof_api import workspace_schemas as w
from traceproof_api.deps import ROLES
from traceproof_api.errors import ApiError, not_found
from traceproof_api.services.accounts import audit
from traceproof_database import models as m

Rows = list[dict[str, Any]]


def update_workspace(
    db: Session, user_id: uuid.UUID, workspace_id: uuid.UUID, body: w.WorkspacePatch
) -> None:
    workspace = db.get_one(m.Workspace, workspace_id)
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(workspace, field, value)
    audit(db, workspace.id, user_id, "workspace.update", workspace)
    db.commit()


# --- Members -----------------------------------------------------------------------------


def list_members(db: Session, workspace_id: uuid.UUID) -> Rows:
    member = m.WorkspaceMembership
    query = (
        select(member.user_id, m.User.email, m.User.name, member.role, member.created_at)
        .join(m.User, m.User.id == member.user_id)
        .where(member.workspace_id == workspace_id)
        .order_by(member.created_at, member.id)
    )
    return [dict(row) for row in db.execute(query).mappings()]


def _locked_members(db: Session, workspace_id: uuid.UUID) -> dict[uuid.UUID, m.WorkspaceMembership]:
    """Locks the workspace, so two owners cannot demote each other at the same moment."""
    db.execute(select(m.Workspace.id).where(m.Workspace.id == workspace_id).with_for_update())
    query = select(m.WorkspaceMembership).where(m.WorkspaceMembership.workspace_id == workspace_id)
    return {row.user_id: row for row in db.scalars(query)}


def _check_change(
    members: dict[uuid.UUID, m.WorkspaceMembership],
    actor_id: uuid.UUID,
    current: str | None,
    new: str | None,
) -> None:
    actor = members.get(actor_id)
    # Checked again under the lock: the actor may have lost the role in the meantime.
    if actor is None or ROLES[actor.role] < ROLES["admin"]:
        raise ApiError(403, "forbidden", "This action requires the admin role")
    if "owner" in (current, new) and actor.role != "owner":
        raise ApiError(403, "forbidden", "Only owners can add, change or remove owners")
    owners = sum(row.role == "owner" for row in members.values())
    if current == "owner" and new != "owner" and owners == 1:
        raise ApiError(409, "last_owner", "A workspace needs at least one owner")


def add_member(db: Session, actor_id: uuid.UUID, workspace_id: uuid.UUID, body: w.MemberIn) -> None:
    members = _locked_members(db, workspace_id)
    _check_change(members, actor_id, None, body.role)
    user = db.scalar(select(m.User).where(m.User.email == body.email))
    if user is None:
        raise ApiError(404, "not_found", "Nobody has registered with this email yet")
    if user.id in members:
        raise ApiError(409, "already_member", "This person is already a member")
    row = m.WorkspaceMembership(workspace_id=workspace_id, user_id=user.id, role=body.role)
    db.add(row)
    db.flush()
    audit(db, workspace_id, actor_id, f"member.add.{body.role}", user)
    db.commit()


def change_member(
    db: Session,
    actor_id: uuid.UUID,
    workspace_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str | None,
) -> None:
    """A role of None removes the member."""
    members = _locked_members(db, workspace_id)
    target = members.get(user_id)
    if target is None:
        raise not_found("Member")
    _check_change(members, actor_id, target.role, role)
    user = db.get_one(m.User, user_id)
    if role is None:
        db.delete(target)
        audit(db, workspace_id, actor_id, "member.remove", user)
    else:
        target.role = role
        audit(db, workspace_id, actor_id, f"member.role.{role}", user)
    db.commit()


def list_audit_events(
    db: Session, workspace_id: uuid.UUID, limit: int, offset: int
) -> tuple[Rows, int]:
    event = m.AuditEvent
    where = event.workspace_id == workspace_id
    total = db.scalar(select(func.count()).select_from(event).where(where)) or 0
    query = (
        select(
            event.id,
            event.action,
            event.target_type,
            event.target_id,
            event.created_at,
            m.User.email.label("actor_email"),
        )
        .outerjoin(m.User, m.User.id == event.actor_user_id)
        .where(where)
        .order_by(event.created_at.desc(), event.id)
    )
    return [dict(r) for r in db.execute(query.limit(limit).offset(offset)).mappings()], total


# --- Prices and provider limits ----------------------------------------------------------


def list_models(db: Session, workspace_id: uuid.UUID) -> list[m.Model]:
    query = select(m.Model).where(m.Model.workspace_id == workspace_id)
    return list(db.scalars(query.order_by(m.Model.provider, m.Model.name)))


def save_model(
    db: Session, user_id: uuid.UUID, workspace_id: uuid.UUID, body: w.ModelIn
) -> m.Model:
    """New prices apply to traces that arrive from now on. Stored costs do not change."""
    values = body.model_dump() | {"price_checked_at": datetime.now(UTC)}
    row = db.scalars(
        pg_insert(m.Model)
        .values(id=uuid.uuid4(), workspace_id=workspace_id, **values)
        .on_conflict_do_update(index_elements=["workspace_id", "provider", "name"], set_=values)
        .returning(m.Model),
        execution_options={"populate_existing": True},
    ).one()
    audit(db, workspace_id, user_id, "model_price.save", row)
    db.commit()
    return row


def delete_model(
    db: Session, user_id: uuid.UUID, workspace_id: uuid.UUID, model_id: uuid.UUID
) -> None:
    row = db.get(m.Model, model_id)
    if row is None or row.workspace_id != workspace_id:
        raise not_found("Model")
    audit(db, workspace_id, user_id, "model_price.delete", row)
    db.delete(row)
    db.commit()


def list_provider_limits(db: Session, workspace_id: uuid.UUID) -> list[m.ProviderConfig]:
    query = select(m.ProviderConfig).where(m.ProviderConfig.workspace_id == workspace_id)
    return list(db.scalars(query.order_by(m.ProviderConfig.provider)))


def save_provider_limit(
    db: Session, user_id: uuid.UUID, workspace_id: uuid.UUID, provider: str, limit: int
) -> m.ProviderConfig:
    row = db.scalars(
        pg_insert(m.ProviderConfig)
        .values(
            id=uuid.uuid4(), workspace_id=workspace_id, provider=provider, max_concurrency=limit
        )
        .on_conflict_do_update(
            index_elements=["workspace_id", "provider"], set_={"max_concurrency": limit}
        )
        .returning(m.ProviderConfig),
        execution_options={"populate_existing": True},
    ).one()
    audit(db, workspace_id, user_id, "provider_limit.save", row)
    db.commit()
    return row


# --- Sessions and feedback ---------------------------------------------------------------


def list_sessions(
    db: Session, project_id: uuid.UUID, q: str | None, limit: int, offset: int
) -> tuple[Rows, int]:
    session, trace = m.Session, m.Trace
    last = func.max(trace.started_at).label("last_at")
    query = (
        select(
            session.id,
            session.external_id,
            session.user_identifier,
            func.count().label("traces"),
            func.count().filter(trace.status == "error").label("errors"),
            func.min(trace.started_at).label("first_at"),
            last,
        )
        .join(trace, trace.session_id == session.id)
        .where(session.project_id == project_id)
        .group_by(session.id)
    )
    if q:
        query = query.where(
            session.external_id.icontains(q, autoescape=True) | (session.user_identifier == q)
        )
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    page = query.order_by(last.desc(), session.id).limit(limit).offset(offset)
    return [dict(row) for row in db.execute(page).mappings()], total


def add_feedback(
    db: Session, project: m.Project, user_id: uuid.UUID | None, body: w.FeedbackIn
) -> uuid.UUID:
    trace = m.Trace
    match = trace.external_id == body.trace_id
    try:
        match = match | (trace.id == uuid.UUID(body.trace_id))
    except ValueError:
        pass
    trace_id = db.scalar(select(trace.id).where(trace.project_id == project.id, match).limit(1))
    if trace_id is None:
        raise not_found("Trace")
    row = m.HumanFeedback(
        project_id=project.id,
        trace_id=trace_id,
        user_id=user_id,
        label=body.label,
        score=body.score,
        comment=body.comment,
    )
    db.add(row)
    db.commit()
    return row.id


def list_feedback(
    db: Session,
    project_id: uuid.UUID,
    *,
    feedback_id: uuid.UUID | None = None,
    trace_id: uuid.UUID | None = None,
    label: str | None = None,
    limit: int = 1,
    offset: int = 0,
) -> tuple[Rows, int]:
    note = m.HumanFeedback
    where = [note.project_id == project_id]
    if feedback_id:
        where.append(note.id == feedback_id)
    if trace_id:
        where.append(note.trace_id == trace_id)
    if label:
        where.append(note.label == label)
    total = db.scalar(select(func.count()).select_from(note).where(*where)) or 0
    query = (
        select(
            note.id,
            note.trace_id,
            note.label,
            note.score,
            note.comment,
            note.created_at,
            m.Trace.name.label("trace_name"),
            m.User.name.label("author"),
        )
        .join(m.Trace, m.Trace.id == note.trace_id)
        .outerjoin(m.User, m.User.id == note.user_id)
        .where(*where)
        .order_by(note.created_at.desc(), note.id)
    )
    return [dict(r) for r in db.execute(query.limit(limit).offset(offset)).mappings()], total


def trace_evaluations(db: Session, trace: m.Trace) -> Rows:
    result, run, job = m.EvaluationResultRow, m.ExperimentRun, m.EvaluationJob
    names = (
        "evaluator",
        "evaluator_version",
        "outcome",
        "score",
        "threshold",
        "explanation",
        "created_at",
    )
    query = (
        select(
            job.id.label("job_id"),
            m.Experiment.name.label("experiment"),
            run.run_number,
            m.DatasetExample.external_id.label("example_id"),
            *(getattr(result, name) for name in names),
        )
        .join(run, run.id == result.experiment_run_id)
        .join(job, job.experiment_run_id == run.id)
        .join(m.Experiment, m.Experiment.id == run.experiment_id)
        .join(m.DatasetExample, m.DatasetExample.id == result.example_id)
        .where(result.project_id == trace.project_id, result.trace_id == trace.id)
        .order_by(result.created_at.desc(), result.evaluator)
    )
    return [dict(row) for row in db.execute(query).mappings()]
