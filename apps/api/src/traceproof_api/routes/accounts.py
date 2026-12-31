from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from traceproof_api import schemas as s
from traceproof_api.deps import (
    Caller,
    Config,
    Db,
    UserId,
    limit_account_attempts,
    limit_auth_attempts,
    limit_sessions,
    require_project,
    require_workspace_role,
)
from traceproof_api.services import accounts
from traceproof_api.workspace_schemas import UserOut
from traceproof_database import models as m

auth = APIRouter(prefix="/auth", tags=["Authentication"])
passwords = [Depends(limit_auth_attempts)]
sessions = [Depends(limit_sessions)]
workspaces = APIRouter(prefix="/workspaces", tags=["Workspaces"])
projects = APIRouter(prefix="/projects", tags=["Projects"])


@auth.post("/register", status_code=201, dependencies=passwords)
def register(body: s.RegisterIn, db: Db, settings: Config) -> s.TokensOut:
    return accounts.register(db, settings, body)


@auth.post("/login", dependencies=passwords)
def login(body: s.LoginIn, db: Db, settings: Config, request: Request) -> s.TokensOut:
    limit_account_attempts(request, settings, body.email)
    return accounts.login(db, settings, body)


@auth.post("/refresh", dependencies=sessions)
def refresh(body: s.RefreshIn, db: Db, settings: Config) -> s.TokensOut:
    return accounts.refresh(db, settings, body.refresh_token)


@auth.post("/logout", status_code=204, dependencies=sessions)
def logout(body: s.RefreshIn, db: Db) -> None:
    """Ends the session that this refresh token belongs to. Unknown tokens are ignored."""
    accounts.logout(db, body.refresh_token)


@auth.get("/me", response_model=UserOut)
def me(db: Db, user_id: UserId) -> m.User:
    return db.get_one(m.User, user_id)


@workspaces.get("")
def list_workspaces(db: Db, user_id: UserId) -> list[s.WorkspaceOut]:
    return accounts.list_workspaces(db, user_id)


@workspaces.post("", status_code=201)
def create_workspace(body: s.WorkspaceIn, db: Db, user_id: UserId) -> s.WorkspaceOut:
    return accounts.create_workspace(db, user_id, body.name)


@projects.post("", status_code=201, response_model=s.ProjectOut)
def create_project(body: s.ProjectIn, db: Db, user_id: UserId) -> m.Project:
    require_workspace_role(db, user_id, body.workspace_id, "member")
    return accounts.create_project(db, user_id, body)


@projects.get("", response_model=s.Page[s.ProjectOut])
def list_projects(
    db: Db,
    user_id: UserId,
    workspace_id: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> dict[str, object]:
    items, total = accounts.list_projects(db, user_id, workspace_id, limit, offset)
    return {"items": items, "total": total}


@projects.get("/{project_id}", response_model=s.ProjectOut)
def get_project(project_id: uuid.UUID, db: Db, caller: Caller) -> m.Project:
    return require_project(db, caller, project_id)


@projects.patch("/{project_id}", response_model=s.ProjectOut)
def update_project(
    project_id: uuid.UUID, body: s.ProjectPatch, db: Db, caller: Caller, user_id: UserId
) -> m.Project:
    project = require_project(db, caller, project_id, "member")
    return accounts.update_project(db, user_id, project, body)


@projects.delete("/{project_id}", status_code=204)
def delete_project(project_id: uuid.UUID, db: Db, caller: Caller, user_id: UserId) -> None:
    accounts.delete_project(db, user_id, require_project(db, caller, project_id, "admin"))


@projects.post("/{project_id}/api-keys", status_code=201)
def create_api_key(
    project_id: uuid.UUID, body: s.ApiKeyIn, db: Db, caller: Caller, user_id: UserId
) -> s.ApiKeyCreated:
    project = require_project(db, caller, project_id, "admin")
    return accounts.create_api_key(db, user_id, project, body)


@projects.get("/{project_id}/api-keys", response_model=list[s.ApiKeyOut])
def list_api_keys(project_id: uuid.UUID, db: Db, caller: Caller) -> list[m.ApiKey]:
    return accounts.list_api_keys(db, require_project(db, caller, project_id, "admin"))


@projects.delete("/{project_id}/api-keys/{key_id}", status_code=204)
def revoke_api_key(
    project_id: uuid.UUID, key_id: uuid.UUID, db: Db, caller: Caller, user_id: UserId
) -> None:
    project = require_project(db, caller, project_id, "admin")
    accounts.revoke_api_key(db, user_id, project, key_id)
