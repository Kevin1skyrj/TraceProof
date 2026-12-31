"""Request and response bodies."""

from __future__ import annotations

import math
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)


def clean(value: Any) -> Any:
    """Replace what PostgreSQL cannot store: NUL characters, lone surrogates, NaN and infinity."""
    if isinstance(value, str):
        return value.replace("\x00", "\ufffd").encode("utf-8", "replace").decode()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)  # JSON has no NaN, although Python reads and writes it
    if isinstance(value, dict):
        return {clean(k): clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [clean(v) for v in value]
    return value


CleanStr = Annotated[str, AfterValidator(clean)]
CleanJson = Annotated[Any, AfterValidator(clean)]
CleanObject = Annotated[dict[str, Any], AfterValidator(clean)]
Name = Annotated[
    str,
    AfterValidator(clean),
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=320,
        pattern=r"^[^@\s\x00]+@[^@\s\x00]+\.[^@\s\x00]+$",
    ),
]
TokenCount = Annotated[int, Field(ge=0, le=10**12)]


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Page[T](BaseModel):
    items: list[T]
    total: int


class CursorPage[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class RegisterIn(Request):
    email: Email
    name: Name
    password: str = Field(min_length=12, max_length=200)


class LoginIn(Request):
    email: Email
    password: str = Field(max_length=200)


class RefreshIn(Request):
    refresh_token: str = Field(max_length=200)


class TokensOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int


class WorkspaceIn(Request):
    name: Name


class WorkspaceOut(Response):
    id: uuid.UUID
    name: str
    slug: str
    trace_retention_days: int
    created_at: datetime
    role: str


class ProjectIn(Request):
    workspace_id: uuid.UUID
    name: Name
    description: CleanStr = Field(default="", max_length=2_000)


class ProjectPatch(Request):
    name: Name | None = None
    description: CleanStr | None = Field(default=None, max_length=2_000)


class ProjectOut(Response):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    slug: str
    description: str
    created_at: datetime


class ApiKeyIn(Request):
    name: Name
    expires_at: AwareDatetime | None = None


class ApiKeyOut(Response):
    id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str = Field(description="Shown once. Only a hash is stored.")


SpanKind = Literal["chain", "llm", "retrieval", "embedding", "rerank", "tool", "other"]
Status = Literal["ok", "error"]


class SpanIn(BaseModel):
    """Unknown fields are ignored, so newer SDKs keep working with an older server."""

    id: str = Field(pattern=r"^[0-9a-zA-Z_-]{1,64}$")
    parent_id: str | None = Field(default=None, max_length=64)
    name: Name
    kind: SpanKind = "other"
    status: Status = "ok"
    started_at: AwareDatetime
    ended_at: AwareDatetime
    time_to_first_token_ms: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    input: CleanJson = None
    output: CleanJson = None
    provider: CleanStr | None = Field(default=None, max_length=50)
    model: CleanStr | None = Field(default=None, max_length=200)
    model_parameters: CleanObject = Field(default_factory=dict)
    prompt_version: CleanStr | None = Field(default=None, max_length=200)
    input_tokens: TokenCount | None = None
    output_tokens: TokenCount | None = None
    estimated_cost_usd: Decimal | None = Field(default=None, ge=0, lt=10**7)
    error_type: CleanStr | None = Field(default=None, max_length=200)
    error_message: CleanStr | None = None
    attributes: CleanObject = Field(default_factory=dict)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.ended_at < self.started_at:
            raise ValueError("ended_at is before started_at")
        return self


class TraceIn(BaseModel):
    id: str = Field(pattern=r"^[0-9a-zA-Z_-]{1,64}$")
    session_id: CleanStr | None = Field(default=None, min_length=1, max_length=200)
    user_id: CleanStr | None = Field(default=None, max_length=200)
    tags: list[Annotated[CleanStr, Field(max_length=100)]] = Field(
        default_factory=list, max_length=50
    )
    metadata: CleanObject = Field(default_factory=dict)
    spans: list[SpanIn] = Field(min_length=1, max_length=5_000)

    @model_validator(mode="after")
    def _is_tree(self) -> Self:
        parents = {s.id: s.parent_id for s in self.spans}
        if len(parents) != len(self.spans):
            raise ValueError("span ids must be unique within a trace")
        if sum(p is None for p in parents.values()) != 1:
            raise ValueError("a trace needs exactly one span without a parent_id")
        acyclic: set[str] = set()
        for start in parents:
            path: set[str] = set()
            node: str | None = start
            while node in parents and node not in acyclic:
                if node in path:
                    raise ValueError("span parents form a cycle")
                path.add(node)
                node = parents[node]
            acyclic |= path
        return self


class BatchIn(Request):
    traces: list[dict[str, Any]] = Field(
        min_length=1,
        max_length=500,
        description="Each item follows the body of POST /traces and is validated on its own.",
    )


class RejectedTrace(BaseModel):
    index: int
    id: str | None
    reason: str


class IngestOut(BaseModel):
    accepted: int
    duplicates: int
    rejected: list[RejectedTrace] = Field(default_factory=list)


class TraceOut(Response):
    id: uuid.UUID
    project_id: uuid.UUID
    external_id: str
    session_id: uuid.UUID | None
    user_identifier: str | None
    name: str
    status: str
    started_at: datetime
    ended_at: datetime
    latency_ms: float
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    tags: list[str]


class TraceDetail(TraceOut):
    input: Any
    output: Any
    attributes: dict[str, Any]


class SpanOut(Response):
    id: uuid.UUID
    external_id: str
    parent_external_id: str | None
    name: str
    kind: str
    status: str
    started_at: datetime
    ended_at: datetime
    latency_ms: float
    time_to_first_token_ms: float | None
    input: Any
    output: Any
    provider: str | None
    model: str | None
    model_parameters: dict[str, Any]
    prompt_version: str | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: float | None
    error_type: str | None
    error_message: str | None
    attributes: dict[str, Any]
