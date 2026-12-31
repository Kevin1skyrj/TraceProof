"""Users, workspaces, projects and API keys."""

from __future__ import annotations

import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from traceproof_api import schemas as s
from traceproof_api import security
from traceproof_api.config import Settings
from traceproof_api.errors import ApiError, not_found, unauthorized
from traceproof_database import models as m


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:80] or "untitled"


def audit(
    db: Session, workspace_id: uuid.UUID, user_id: uuid.UUID, action: str, target: m.Identified
) -> None:
    """Added to the caller's transaction, so an action and its record commit together."""
    db.add(
        m.AuditEvent(
            workspace_id=workspace_id,
            actor_user_id=user_id,
            action=action,
            target_type=type(target).__name__,
            target_id=str(target.id),
            request_id=structlog.contextvars.get_contextvars().get("request_id"),
        )
    )


def _issue_tokens(
    db: Session, settings: Settings, user_id: uuid.UUID, family_id: uuid.UUID
) -> s.TokensOut:
    refresh = security.new_secret()
    db.add(
        m.RefreshToken(
            user_id=user_id,
            family_id=family_id,
            token_hash=security.hash_secret(refresh),
            expires_at=datetime.now(UTC) + timedelta(days=settings.refresh_token_days),
        )
    )
    access = security.create_access_token(
        user_id, settings.jwt_secret.get_secret_value(), settings.access_token_minutes
    )
    return s.TokensOut(
        access_token=access, refresh_token=refresh, expires_in=settings.access_token_minutes * 60
    )


def register(db: Session, settings: Settings, body: s.RegisterIn) -> s.TokensOut:
    if not settings.allow_registration:
        raise ApiError(403, "registration_closed", "This server does not accept new accounts")
    user = m.User(
        email=body.email, name=body.name, password_hash=security.hash_password(body.password)
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(409, "email_taken", "This email is already registered") from None
    _add_workspace(db, user.id, f"{body.name}'s workspace")
    tokens = _issue_tokens(db, settings, user.id, uuid.uuid4())
    db.commit()
    return tokens


def login(db: Session, settings: Settings, body: s.LoginIn) -> s.TokensOut:
    user = db.scalar(select(m.User).where(m.User.email == body.email))
    valid = security.verify_password(body.password, user.password_hash if user else None)
    if user is None or not valid or not user.is_active:
        raise unauthorized("Incorrect email or password")
    tokens = _issue_tokens(db, settings, user.id, uuid.uuid4())
    db.commit()
    return tokens


def refresh(db: Session, settings: Settings, token: str) -> s.TokensOut:
    now = datetime.now(UTC)
    row = db.scalar(
        select(m.RefreshToken)
        .where(m.RefreshToken.token_hash == security.hash_secret(token))
        .with_for_update()
    )
    if row is None or row.revoked_at or row.expires_at <= now:
        raise unauthorized("Invalid refresh token")
    if row.used_at:
        # A second use means the token was copied. End the session for both holders.
        db.execute(
            update(m.RefreshToken)
            .where(m.RefreshToken.family_id == row.family_id)
            .values(revoked_at=now)
        )
        db.commit()
        raise unauthorized("Invalid refresh token")
    user = db.get(m.User, row.user_id)
    if user is None or not user.is_active:
        raise unauthorized("Invalid refresh token")
    row.used_at = now
    tokens = _issue_tokens(db, settings, row.user_id, row.family_id)
    db.commit()
    return tokens


def logout(db: Session, token: str) -> None:
    family = select(m.RefreshToken.family_id).where(
        m.RefreshToken.token_hash == security.hash_secret(token)
    )
    db.execute(
        update(m.RefreshToken)
        .where(m.RefreshToken.family_id.in_(family), m.RefreshToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )
    db.commit()


def _add_workspace(db: Session, user_id: uuid.UUID, name: str) -> m.Workspace:
    workspace = m.Workspace(name=name[:200], slug=f"{slugify(name)}-{secrets.token_hex(4)}")
    db.add(workspace)
    db.flush()
    db.add(m.WorkspaceMembership(workspace_id=workspace.id, user_id=user_id, role="owner"))
    audit(db, workspace.id, user_id, "workspace.create", workspace)
    return workspace


def _workspace_out(workspace: m.Workspace, role: str) -> s.WorkspaceOut:
    return s.WorkspaceOut(
        id=workspace.id,
        name=workspace.name,
        slug=workspace.slug,
        trace_retention_days=workspace.trace_retention_days,
        created_at=workspace.created_at,
        role=role,
    )


def create_workspace(db: Session, user_id: uuid.UUID, name: str) -> s.WorkspaceOut:
    workspace = _add_workspace(db, user_id, name)
    db.commit()
    return _workspace_out(workspace, "owner")


def list_workspaces(db: Session, user_id: uuid.UUID) -> list[s.WorkspaceOut]:
    rows = db.execute(
        select(m.Workspace, m.WorkspaceMembership.role)
        .join(m.WorkspaceMembership, m.WorkspaceMembership.workspace_id == m.Workspace.id)
        .where(m.WorkspaceMembership.user_id == user_id)
        .order_by(m.Workspace.created_at, m.Workspace.id)
    )
    return [_workspace_out(workspace, role) for workspace, role in rows]


def create_project(db: Session, user_id: uuid.UUID, body: s.ProjectIn) -> m.Project:
    project = m.Project(
        workspace_id=body.workspace_id,
        name=body.name,
        slug=slugify(body.name),
        description=body.description,
    )
    db.add(project)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise ApiError(
            409, "project_exists", "The workspace already has a project with this name"
        ) from None
    audit(db, project.workspace_id, user_id, "project.create", project)
    db.commit()
    return project


def list_projects(
    db: Session, user_id: uuid.UUID, workspace_id: uuid.UUID | None, limit: int, offset: int
) -> tuple[list[m.Project], int]:
    query = (
        select(m.Project)
        .join(
            m.WorkspaceMembership,
            m.WorkspaceMembership.workspace_id == m.Project.workspace_id,
        )
        .where(m.WorkspaceMembership.user_id == user_id)
    )
    if workspace_id:
        query = query.where(m.Project.workspace_id == workspace_id)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    ordered = query.order_by(m.Project.created_at.desc(), m.Project.id)
    return list(db.scalars(ordered.limit(limit).offset(offset))), total


def update_project(
    db: Session, user_id: uuid.UUID, project: m.Project, body: s.ProjectPatch
) -> m.Project:
    """The slug stays fixed, because links and configuration may refer to it."""
    for field, value in body.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(project, field, value)
    audit(db, project.workspace_id, user_id, "project.update", project)
    db.commit()
    return project


def delete_project(db: Session, user_id: uuid.UUID, project: m.Project) -> None:
    audit(db, project.workspace_id, user_id, "project.delete", project)
    db.delete(project)
    db.commit()


def create_api_key(
    db: Session, user_id: uuid.UUID, project: m.Project, body: s.ApiKeyIn
) -> s.ApiKeyCreated:
    secret = security.new_secret(security.API_KEY_PREFIX)
    key = m.ApiKey(
        project_id=project.id,
        name=body.name,
        prefix=secret[:10],
        key_hash=security.hash_secret(secret),
        created_by=user_id,
        expires_at=body.expires_at,
    )
    db.add(key)
    db.flush()
    audit(db, project.workspace_id, user_id, "api_key.create", key)
    db.commit()
    return s.ApiKeyCreated(**s.ApiKeyOut.model_validate(key).model_dump(), key=secret)


def list_api_keys(db: Session, project: m.Project) -> list[m.ApiKey]:
    query = select(m.ApiKey).where(m.ApiKey.project_id == project.id)
    return list(db.scalars(query.order_by(m.ApiKey.created_at.desc(), m.ApiKey.id)))


def revoke_api_key(db: Session, user_id: uuid.UUID, project: m.Project, key_id: uuid.UUID) -> None:
    key = db.get(m.ApiKey, key_id)
    if key is None or key.project_id != project.id:
        raise not_found("API key")
    if key.revoked_at is None:
        key.revoked_at = datetime.now(UTC)
        audit(db, project.workspace_id, user_id, "api_key.revoke", key)
        db.commit()
