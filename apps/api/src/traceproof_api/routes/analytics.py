from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime

from traceproof_api import analytics_schemas as a
from traceproof_api.deps import Db, SelectedProject
from traceproof_api.errors import ApiError
from traceproof_api.services import analytics as service

router = APIRouter(prefix="/analytics", tags=["Analytics"])


def window(start: AwareDatetime | None = None, end: AwareDatetime | None = None) -> service.Window:
    """The last seven days by default."""
    until = end or datetime.now(UTC)
    try:
        since = start or until - timedelta(days=7)
    except OverflowError:
        raise ApiError(422, "validation_error", "end is out of range") from None
    if not timedelta(0) < until - since <= timedelta(days=366):
        raise ApiError(422, "validation_error", "start must be before end, by at most 366 days")
    return service.Window(since, until)


InWindow = Annotated[service.Window, Depends(window)]


@router.get("/overview")
def overview(db: Db, project: SelectedProject, w: InWindow) -> a.Overview:
    return service.overview(db, project.id, w)


@router.get("/latency")
def latency(db: Db, project: SelectedProject, w: InWindow) -> a.Latency:
    return service.latency(db, project.id, w)


@router.get("/cost")
def cost(db: Db, project: SelectedProject, w: InWindow) -> a.Cost:
    """Estimated from configured prices. It is not what a provider billed."""
    return service.cost(db, project.id, w)


@router.get("/quality")
def quality(db: Db, project: SelectedProject, w: InWindow) -> a.Quality:
    return service.quality(db, project.id, w)


@router.get("/failures")
def failures(db: Db, project: SelectedProject, w: InWindow) -> a.Failures:
    return service.failures(db, project.id, w)
