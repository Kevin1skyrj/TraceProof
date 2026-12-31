from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query

from traceproof_api import schemas as s
from traceproof_api import workspace_schemas as w
from traceproof_api.deps import (
    Caller,
    Db,
    SelectedProject,
    UserId,
    require_project,
    require_workspace_role,
)
from traceproof_api.errors import ApiError
from traceproof_api.services import accounts
from traceproof_api.services import workspaces as service
from traceproof_database import models as m

workspace = APIRouter(prefix="/workspaces/{workspace_id}", tags=["Workspaces"])
sessions = APIRouter(prefix="/sessions", tags=["Tracing"])
feedback = APIRouter(prefix="/feedback", tags=["Human feedback"])

Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
Search = Annotated[str | None, Query(max_length=200)]


@workspace.patch("")
def update_workspace(
    workspace_id: uuid.UUID, body: w.WorkspacePatch, db: Db, user_id: UserId
) -> s.WorkspaceOut:
    require_workspace_role(db, user_id, workspace_id, "admin")
    service.update_workspace(db, user_id, workspace_id, body)
    return next(x for x in accounts.list_workspaces(db, user_id) if x.id == workspace_id)


@workspace.get("/members", response_model=list[w.MemberOut])
def list_members(workspace_id: uuid.UUID, db: Db, user_id: UserId) -> service.Rows:
    require_workspace_role(db, user_id, workspace_id, "viewer")
    return service.list_members(db, workspace_id)


@workspace.post("/members", status_code=201, response_model=list[w.MemberOut])
def add_member(workspace_id: uuid.UUID, body: w.MemberIn, db: Db, user_id: UserId) -> service.Rows:
    """The person must have an account. No invitation email is sent."""
    require_workspace_role(db, user_id, workspace_id, "admin")
    service.add_member(db, user_id, workspace_id, body)
    return service.list_members(db, workspace_id)


@workspace.patch("/members/{member_id}", response_model=list[w.MemberOut])
def change_role(
    workspace_id: uuid.UUID, member_id: uuid.UUID, body: w.MemberPatch, db: Db, user_id: UserId
) -> service.Rows:
    require_workspace_role(db, user_id, workspace_id, "admin")
    service.change_member(db, user_id, workspace_id, member_id, body.role)
    return service.list_members(db, workspace_id)


@workspace.delete("/members/{member_id}", status_code=204)
def remove_member(workspace_id: uuid.UUID, member_id: uuid.UUID, db: Db, user_id: UserId) -> None:
    require_workspace_role(db, user_id, workspace_id, "admin")
    service.change_member(db, user_id, workspace_id, member_id, None)


@workspace.get("/audit-events", response_model=s.Page[w.AuditEventOut])
def list_audit_events(
    workspace_id: uuid.UUID, db: Db, user_id: UserId, limit: Limit = 50, offset: Offset = 0
) -> dict[str, Any]:
    require_workspace_role(db, user_id, workspace_id, "admin")
    items, total = service.list_audit_events(db, workspace_id, limit, offset)
    return {"items": items, "total": total}


@workspace.get("/models", response_model=list[w.ModelOut])
def list_models(workspace_id: uuid.UUID, db: Db, user_id: UserId) -> list[m.Model]:
    require_workspace_role(db, user_id, workspace_id, "viewer")
    return service.list_models(db, workspace_id)


@workspace.put("/models", response_model=w.ModelOut)
def save_model(workspace_id: uuid.UUID, body: w.ModelIn, db: Db, user_id: UserId) -> m.Model:
    """Sets a price. TraceProof ships with none, because prices change."""
    require_workspace_role(db, user_id, workspace_id, "admin")
    return service.save_model(db, user_id, workspace_id, body)


@workspace.delete("/models/{model_id}", status_code=204)
def delete_model(workspace_id: uuid.UUID, model_id: uuid.UUID, db: Db, user_id: UserId) -> None:
    require_workspace_role(db, user_id, workspace_id, "admin")
    service.delete_model(db, user_id, workspace_id, model_id)


@workspace.get("/provider-limits", response_model=list[w.ProviderOut])
def list_provider_limits(
    workspace_id: uuid.UUID, db: Db, user_id: UserId
) -> list[m.ProviderConfig]:
    require_workspace_role(db, user_id, workspace_id, "viewer")
    return service.list_provider_limits(db, workspace_id)


@workspace.put("/provider-limits/{provider}", response_model=w.ProviderOut)
def save_provider_limit(
    workspace_id: uuid.UUID,
    provider: Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{1,50}$")],
    body: w.ProviderLimit,
    db: Db,
    user_id: UserId,
) -> m.ProviderConfig:
    require_workspace_role(db, user_id, workspace_id, "admin")
    return service.save_provider_limit(db, user_id, workspace_id, provider, body.max_concurrency)


def _no_nul(*values: str | None) -> None:
    if any("\x00" in value for value in values if value):
        raise ApiError(422, "validation_error", "Filters cannot contain NUL characters")


@sessions.get("", response_model=s.Page[w.SessionOut])
def list_sessions(
    db: Db, project: SelectedProject, q: Search = None, limit: Limit = 50, offset: Offset = 0
) -> dict[str, Any]:
    _no_nul(q)
    items, total = service.list_sessions(db, project.id, q, limit, offset)
    return {"items": items, "total": total}


@feedback.post("", status_code=201, response_model=w.FeedbackOut)
def add_feedback(
    body: w.FeedbackIn, db: Db, caller: Caller, project: SelectedProject
) -> dict[str, Any]:
    """An API key can send feedback from an application's own users."""
    require_project(db, caller, project.id, "member")
    feedback_id = service.add_feedback(db, project, caller.user_id, body)
    return service.list_feedback(db, project.id, feedback_id=feedback_id)[0][0]


@feedback.get("", response_model=s.Page[w.FeedbackOut])
def list_feedback(
    db: Db,
    project: SelectedProject,
    trace_id: uuid.UUID | None = None,
    label: Annotated[str | None, Query(max_length=50)] = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    _no_nul(label)
    items, total = service.list_feedback(
        db, project.id, trace_id=trace_id, label=label, limit=limit, offset=offset
    )
    return {"items": items, "total": total}
