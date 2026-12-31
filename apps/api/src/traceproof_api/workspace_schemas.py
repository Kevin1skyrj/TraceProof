"""Bodies for workspace settings, members, prices, sessions and feedback."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from traceproof_api.schemas import CleanStr, Email, Name, Request, Response

Role = Literal["owner", "admin", "member", "viewer"]
Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, pattern=r"^[^\x00]+$")]
ProviderName = Annotated[Key, Field(max_length=50)]
ModelName = Annotated[Key, Field(max_length=200)]
UsdPerMillion = Annotated[Decimal, Field(ge=0, lt=1_000_000)]


class UserOut(Response):
    id: uuid.UUID
    email: str
    name: str


class WorkspacePatch(Request):
    name: Name | None = None
    trace_retention_days: int | None = Field(default=None, ge=1, le=3_650)


class MemberIn(Request):
    email: Email
    role: Role


class MemberPatch(Request):
    role: Role


class MemberOut(Response):
    user_id: uuid.UUID
    email: str
    name: str
    role: str
    created_at: datetime


class AuditEventOut(Response):
    id: uuid.UUID
    action: str
    target_type: str
    target_id: str
    actor_email: str | None
    created_at: datetime


class ModelIn(Request):
    provider: ProviderName
    name: ModelName
    input_usd_per_million: UsdPerMillion
    output_usd_per_million: UsdPerMillion | None = None
    price_source: CleanStr = Field(
        min_length=1, max_length=2_000, description="Where the price was read, such as a URL"
    )


class ModelOut(Response):
    id: uuid.UUID
    provider: str
    name: str
    input_usd_per_million: float | None
    output_usd_per_million: float | None
    price_source: str | None
    price_checked_at: datetime | None


class ProviderLimit(Request):
    max_concurrency: int = Field(ge=1, le=256)


class ProviderOut(Response):
    provider: str
    max_concurrency: int


class SessionOut(Response):
    id: uuid.UUID
    external_id: str
    user_identifier: str | None
    traces: int
    errors: int
    first_at: datetime
    last_at: datetime


class FeedbackIn(Request):
    trace_id: Annotated[Key, Field(max_length=64)] = Field(
        description="The trace's id, or the id that the SDK gave it"
    )
    label: Annotated[Key, Field(max_length=50)]
    score: float | None = Field(default=None, ge=0, le=1)
    comment: CleanStr = Field(default="", max_length=10_000)


class FeedbackOut(Response):
    id: uuid.UUID
    trace_id: uuid.UUID
    trace_name: str
    label: str
    score: float | None
    comment: str
    author: str | None
    created_at: datetime


class TraceEvaluation(Response):
    job_id: uuid.UUID
    experiment: str
    run_number: int
    example_id: str
    evaluator: str
    evaluator_version: str
    outcome: str
    score: float | None
    threshold: float | None
    explanation: str
    created_at: datetime
