"""Authentication, authorization and rate limiting as FastAPI dependencies."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, cast

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from traceproof_api.config import Settings
from traceproof_api.errors import ApiError, not_found, unauthorized
from traceproof_api.ratelimit import RateLimiter
from traceproof_api.security import API_KEY_PREFIX, hash_secret, read_access_token
from traceproof_database import models as m

ROLES = {"viewer": 0, "member": 1, "admin": 2, "owner": 3}
_bearer = HTTPBearer(auto_error=False, description="An access token or a project API key")


def get_db(request: Request) -> Iterator[Session]:
    """Services commit. Anything left uncommitted is rolled back on close."""
    with request.app.state.session_factory() as session:
        yield session


def settings_of(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


Db = Annotated[Session, Depends(get_db)]
Config = Annotated[Settings, Depends(settings_of)]


@dataclass(frozen=True)
class Principal:
    """Either a signed-in user or an API key that belongs to one project."""

    user_id: uuid.UUID | None = None
    api_key_project_id: uuid.UUID | None = None


def _limit(request: Request, key: str, limit: int) -> None:
    limiter: RateLimiter = request.app.state.rate_limiter
    if (wait := limiter.retry_after(key, limit)) is not None:
        raise ApiError(429, "rate_limited", "Too many requests", headers={"Retry-After": str(wait)})


def _host(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def limit_auth_attempts(request: Request, settings: Config) -> None:
    """For passwords and new accounts. Behind a proxy, all its users share this limit unless
    uvicorn is told to trust the proxy's X-Forwarded-For (--forwarded-allow-ips)."""
    _limit(request, f"auth:{_host(request)}", settings.auth_rate_limit_per_minute)


def limit_account_attempts(request: Request, settings: Settings, email: str) -> None:
    """Holds whatever address the guesses come from."""
    _limit(request, f"account:{hash_secret(email)}", settings.auth_rate_limit_per_minute)


def limit_sessions(request: Request, settings: Config) -> None:
    """Refresh tokens cannot be guessed, so the ordinary limit is enough."""
    _limit(request, f"session:{_host(request)}", settings.rate_limit_per_minute)


def get_principal(
    request: Request,
    db: Db,
    settings: Config,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Principal:
    if credentials is None:
        raise unauthorized()
    token = credentials.credentials
    if token.startswith(API_KEY_PREFIX):
        now = datetime.now(UTC)
        key = db.scalar(select(m.ApiKey).where(m.ApiKey.key_hash == hash_secret(token)))
        if key is None or key.revoked_at or (key.expires_at and key.expires_at <= now):
            raise unauthorized("Invalid API key")
        # Coarse on purpose: a write on every request would serialize busy clients.
        if key.last_used_at is None or now - key.last_used_at > timedelta(minutes=5):
            key.last_used_at = now
            db.commit()
        principal, limit_key = Principal(api_key_project_id=key.project_id), f"key:{key.id}"
    else:
        user_id = read_access_token(token, settings.jwt_secret.get_secret_value())
        user = db.get(m.User, user_id) if user_id else None
        if user is None or not user.is_active:
            raise unauthorized("Invalid or expired access token")
        principal, limit_key = Principal(user_id=user.id), f"user:{user.id}"
    _limit(request, limit_key, settings.rate_limit_per_minute)
    return principal


Caller = Annotated[Principal, Depends(get_principal)]


def get_user_id(principal: Caller) -> uuid.UUID:
    if principal.user_id is None:
        raise ApiError(403, "user_required", "API keys cannot perform this action")
    return principal.user_id


UserId = Annotated[uuid.UUID, Depends(get_user_id)]


def require_workspace_role(
    db: Session, user_id: uuid.UUID, workspace_id: uuid.UUID, minimum: str
) -> None:
    role = db.scalar(
        select(m.WorkspaceMembership.role).where(
            m.WorkspaceMembership.workspace_id == workspace_id,
            m.WorkspaceMembership.user_id == user_id,
        )
    )
    if role is None:
        raise not_found("Workspace")
    if ROLES[role] < ROLES[minimum]:
        raise ApiError(403, "forbidden", f"This action requires the {minimum} role")


def require_project(
    db: Session, principal: Principal, project_id: uuid.UUID, minimum: str = "viewer"
) -> m.Project:
    """The only path to a project's data. API keys act as members of their own project."""
    project = db.get(m.Project, project_id)
    if project is None:
        raise not_found("Project")
    if principal.api_key_project_id is not None:
        if principal.api_key_project_id != project_id:
            raise not_found("Project")
        if ROLES[minimum] > ROLES["member"]:
            raise ApiError(403, "user_required", "API keys cannot perform this action")
        return project
    if principal.user_id is None:
        raise unauthorized()
    try:
        require_workspace_role(db, principal.user_id, project.workspace_id, minimum)
    except ApiError as exc:
        raise (not_found("Project") if exc.status == 404 else exc) from None
    return project


def selected_project(db: Db, principal: Caller, project_id: uuid.UUID | None = None) -> m.Project:
    """``?project_id=`` for users; implied for API keys."""
    chosen = project_id or principal.api_key_project_id
    if chosen is None:
        raise ApiError(422, "project_required", "Pass the project_id query parameter")
    return require_project(db, principal, chosen)


SelectedProject = Annotated[m.Project, Depends(selected_project)]
