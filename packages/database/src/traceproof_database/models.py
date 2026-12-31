"""SQLAlchemy models.

Two rules shape this schema:

* Tenant isolation is structural. Children of a project-owned row reference
  ``(project_id, id)`` rather than ``id`` alone, so the database rejects a span,
  run or result that points into another project.
* Idempotency is structural. Natural keys carry unique constraints, so a retried
  request or task cannot create a second row.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    MetaData,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from traceproof_core.evaluation import JobStatus, Outcome

JSONObject = dict[str, Any]
Money = Numeric(28, 10)


def _one_of(column: str, values: list[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map: ClassVar = {
        datetime: DateTime(timezone=True),
        JSONObject: JSONB,
        list[Any]: JSONB,
        Decimal: Money,
    }


class Identified:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ProjectOwned(Identified):
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))


def _same_project(column: str, target: str, ondelete: str = "CASCADE") -> ForeignKeyConstraint:
    """A foreign key that can only reach rows in the same project.

    Use NO ACTION rather than RESTRICT to protect a row: RESTRICT is checked at once and
    would make deleting a whole project fail halfway through its own cascade.
    """
    return ForeignKeyConstraint(
        ["project_id", column], [f"{target}.project_id", f"{target}.id"], ondelete=ondelete
    )


# --- Identity and tenancy ----------------------------------------------------------------


class User(Identified, Base):
    __tablename__ = "users"
    __table_args__ = (CheckConstraint("email = lower(email)", name="email_lowercase"),)

    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(server_default=text("true"))


class RefreshToken(Identified, Base):
    """Single use. Presenting a used token revokes every token in its family."""

    __tablename__ = "refresh_tokens"
    __table_args__ = (Index(None, "family_id"), Index(None, "user_id"))

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    family_id: Mapped[uuid.UUID]
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]
    used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class Workspace(Identified, Base):
    __tablename__ = "workspaces"
    __table_args__ = (CheckConstraint("trace_retention_days > 0", name="retention_positive"),)

    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(100), unique=True)
    trace_retention_days: Mapped[int] = mapped_column(server_default=text("30"))


class WorkspaceMembership(Identified, Base):
    __tablename__ = "workspace_memberships"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id"),
        CheckConstraint(_one_of("role", ["owner", "admin", "member", "viewer"]), name="role"),
        Index(None, "user_id"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    role: Mapped[str] = mapped_column(String(20))


class Project(Identified, Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("workspace_id", "slug"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(100))
    description: Mapped[str] = mapped_column(Text, server_default="")


class ApiKey(ProjectOwned, Base):
    """Only a hash is stored. ``prefix`` lets people recognise a key in a list."""

    __tablename__ = "api_keys"
    __table_args__ = (Index(None, "project_id"),)

    name: Mapped[str] = mapped_column(String(200))
    prefix: Mapped[str] = mapped_column(String(16))
    key_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    last_used_at: Mapped[datetime | None]
    expires_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]


class AuditEvent(Identified, Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index(None, "workspace_id", "created_at"),)

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    action: Mapped[str] = mapped_column(String(100))
    target_type: Mapped[str] = mapped_column(String(100))
    target_id: Mapped[str] = mapped_column(String(100))
    request_id: Mapped[str | None] = mapped_column(String(64))
    details: Mapped[JSONObject] = mapped_column(server_default=text("'{}'::jsonb"))


# --- Models and prompts ------------------------------------------------------------------


class ProviderConfig(Identified, Base):
    """Per-workspace limits for a provider that the operator set up.

    Endpoints and keys come only from the server's environment. If a workspace could choose
    them, it could have the server send its credentials to any host.
    """

    __tablename__ = "provider_configs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "provider"),
        CheckConstraint("max_concurrency > 0", name="concurrency_positive"),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(50))
    max_concurrency: Mapped[int] = mapped_column(server_default=text("4"))


class Model(Identified, Base):
    """User-supplied prices. A null price makes the estimated cost unknown, not zero."""

    __tablename__ = "models"
    __table_args__ = (
        UniqueConstraint("workspace_id", "provider", "name"),
        CheckConstraint(
            "input_usd_per_million >= 0 AND output_usd_per_million >= 0", name="price_nonnegative"
        ),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(50))
    name: Mapped[str] = mapped_column(String(200))
    input_usd_per_million: Mapped[Decimal | None]
    output_usd_per_million: Mapped[Decimal | None]
    price_source: Mapped[str | None] = mapped_column(Text)
    price_checked_at: Mapped[datetime | None]


class PromptTemplate(ProjectOwned, Base):
    __tablename__ = "prompt_templates"
    __table_args__ = (UniqueConstraint("project_id", "name"), UniqueConstraint("project_id", "id"))

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, server_default="")


class PromptVersion(ProjectOwned, Base):
    __tablename__ = "prompt_versions"
    __table_args__ = (
        UniqueConstraint("template_id", "version"),
        UniqueConstraint("project_id", "id"),
        _same_project("template_id", "prompt_templates"),
        CheckConstraint("version > 0", name="version_positive"),
    )

    template_id: Mapped[uuid.UUID]
    version: Mapped[int]
    content: Mapped[str] = mapped_column(Text)
    variables: Mapped[list[Any]] = mapped_column(server_default=text("'[]'::jsonb"))
    content_hash: Mapped[str] = mapped_column(String(64))
    note: Mapped[str] = mapped_column(Text, server_default="")


# --- Tracing -----------------------------------------------------------------------------


class Session(ProjectOwned, Base):
    __tablename__ = "sessions"
    __table_args__ = (
        UniqueConstraint("project_id", "external_id"),
        UniqueConstraint("project_id", "id"),
    )

    external_id: Mapped[str] = mapped_column(String(200))
    user_identifier: Mapped[str | None] = mapped_column(String(200))


class Trace(ProjectOwned, Base):
    """``external_id`` is chosen by the SDK, which makes resending a batch safe."""

    __tablename__ = "traces"
    __table_args__ = (
        UniqueConstraint("project_id", "external_id"),
        UniqueConstraint("project_id", "id"),
        _same_project("session_id", "sessions", ondelete="NO ACTION"),
        CheckConstraint(_one_of("status", ["ok", "error"]), name="status"),
        CheckConstraint("ended_at >= started_at", name="time_order"),
        Index(None, "project_id", "started_at"),
        Index(None, "project_id", "status", "started_at"),
        Index(None, "session_id"),
        Index("ix_traces_tags", "tags", postgresql_using="gin"),
    )

    external_id: Mapped[str] = mapped_column(String(64))
    session_id: Mapped[uuid.UUID | None]
    user_identifier: Mapped[str | None] = mapped_column(String(200))
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(10))
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    latency_ms: Mapped[float]
    input: Mapped[Any | None] = mapped_column(JSONB)
    output: Mapped[Any | None] = mapped_column(JSONB)
    # Null means the application did not report usage. It is never coerced to zero.
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    estimated_cost_usd: Mapped[Decimal | None]
    tags: Mapped[list[Any]] = mapped_column(server_default=text("'[]'::jsonb"))
    attributes: Mapped[JSONObject] = mapped_column(server_default=text("'{}'::jsonb"))


class Span(ProjectOwned, Base):
    """``parent_external_id`` is not a foreign key: children can arrive before parents."""

    __tablename__ = "spans"
    __table_args__ = (
        UniqueConstraint("trace_id", "external_id"),
        _same_project("trace_id", "traces"),
        CheckConstraint(
            _one_of("kind", ["chain", "llm", "retrieval", "embedding", "rerank", "tool", "other"]),
            name="kind",
        ),
        CheckConstraint(_one_of("status", ["ok", "error"]), name="status"),
        CheckConstraint("ended_at >= started_at", name="time_order"),
        Index(None, "project_id", "kind", "started_at"),
    )

    trace_id: Mapped[uuid.UUID]
    external_id: Mapped[str] = mapped_column(String(64))
    parent_external_id: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(10))
    started_at: Mapped[datetime]
    ended_at: Mapped[datetime]
    latency_ms: Mapped[float]
    time_to_first_token_ms: Mapped[float | None]
    input: Mapped[Any | None] = mapped_column(JSONB)
    output: Mapped[Any | None] = mapped_column(JSONB)
    provider: Mapped[str | None] = mapped_column(String(50))
    model: Mapped[str | None] = mapped_column(String(200))
    model_parameters: Mapped[JSONObject] = mapped_column(server_default=text("'{}'::jsonb"))
    prompt_version: Mapped[str | None] = mapped_column(String(200))
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    estimated_cost_usd: Mapped[Decimal | None]
    error_type: Mapped[str | None] = mapped_column(String(200))
    error_message: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[JSONObject] = mapped_column(server_default=text("'{}'::jsonb"))


class UsageMetric(ProjectOwned, Base):
    """Hourly totals of model calls whose traces have been deleted by retention.

    ``*_unknown`` counts calls whose usage was not reported.
    """

    __tablename__ = "usage_metrics"
    __table_args__ = (UniqueConstraint("project_id", "bucket", "provider", "model"),)

    bucket: Mapped[datetime]
    provider: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(200))
    requests: Mapped[int] = mapped_column(BigInteger)
    errors: Mapped[int] = mapped_column(BigInteger)
    input_tokens: Mapped[int] = mapped_column(BigInteger)
    output_tokens: Mapped[int] = mapped_column(BigInteger)
    tokens_unknown: Mapped[int] = mapped_column(BigInteger)
    estimated_cost_usd: Mapped[Decimal]
    cost_unknown: Mapped[int] = mapped_column(BigInteger)


# --- Datasets ----------------------------------------------------------------------------


class Dataset(ProjectOwned, Base):
    __tablename__ = "datasets"
    __table_args__ = (UniqueConstraint("project_id", "name"), UniqueConstraint("project_id", "id"))

    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, server_default="")


class DatasetVersion(ProjectOwned, Base):
    __tablename__ = "dataset_versions"
    __table_args__ = (
        UniqueConstraint("dataset_id", "version"),
        UniqueConstraint("project_id", "id"),
        _same_project("dataset_id", "datasets"),
        CheckConstraint("version > 0", name="version_positive"),
    )

    dataset_id: Mapped[uuid.UUID]
    version: Mapped[int]
    content_hash: Mapped[str] = mapped_column(String(64))
    example_count: Mapped[int]
    note: Mapped[str] = mapped_column(Text, server_default="")


class DatasetExample(ProjectOwned, Base):
    __tablename__ = "dataset_examples"
    __table_args__ = (
        UniqueConstraint("dataset_version_id", "external_id"),
        UniqueConstraint("project_id", "id"),
        _same_project("dataset_version_id", "dataset_versions"),
        CheckConstraint(_one_of("split", ["dev", "held_out"]), name="split"),
        CheckConstraint(
            _one_of("provenance", ["synthetic", "public", "human", "production"]),
            name="provenance",
        ),
    )

    dataset_version_id: Mapped[uuid.UUID]
    external_id: Mapped[str] = mapped_column(String(200))
    category: Mapped[str] = mapped_column(String(100))
    difficulty: Mapped[str] = mapped_column(String(20))
    split: Mapped[str] = mapped_column(String(20))
    provenance: Mapped[str] = mapped_column(String(20))
    input: Mapped[JSONObject]
    expected: Mapped[JSONObject]
    criteria: Mapped[list[Any]] = mapped_column(server_default=text("'[]'::jsonb"))


# --- Experiments and evaluation ----------------------------------------------------------


class EvaluatorDefinition(ProjectOwned, Base):
    """An evaluator version that a project has used, with the settings of its first use."""

    __tablename__ = "evaluator_definitions"
    __table_args__ = (UniqueConstraint("project_id", "name", "version"),)

    name: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(50))
    category: Mapped[str] = mapped_column(String(50))
    config: Mapped[JSONObject] = mapped_column(server_default=text("'{}'::jsonb"))


class Experiment(ProjectOwned, Base):
    """``config`` is frozen at creation and ``config_hash`` identifies it."""

    __tablename__ = "experiments"
    __table_args__ = (
        UniqueConstraint("project_id", "id"),
        _same_project("dataset_version_id", "dataset_versions", ondelete="NO ACTION"),
        _same_project("prompt_version_id", "prompt_versions", ondelete="NO ACTION"),
        Index(None, "project_id", "created_at"),
    )

    name: Mapped[str] = mapped_column(String(200))
    dataset_version_id: Mapped[uuid.UUID]
    prompt_version_id: Mapped[uuid.UUID | None]
    config: Mapped[JSONObject]
    config_hash: Mapped[str] = mapped_column(String(64))


class ExperimentRun(ProjectOwned, Base):
    __tablename__ = "experiment_runs"
    __table_args__ = (
        UniqueConstraint("experiment_id", "run_number"),
        UniqueConstraint("project_id", "id"),
        _same_project("experiment_id", "experiments"),
    )

    experiment_id: Mapped[uuid.UUID]
    run_number: Mapped[int]


class EvaluationJob(ProjectOwned, Base):
    __tablename__ = "evaluation_jobs"
    __table_args__ = (
        UniqueConstraint("project_id", "idempotency_key"),
        UniqueConstraint("experiment_run_id"),
        UniqueConstraint("project_id", "id"),
        _same_project("experiment_run_id", "experiment_runs"),
        CheckConstraint(_one_of("status", [s.value for s in JobStatus]), name="status"),
        CheckConstraint(
            "completed_items >= 0 AND failed_items >= 0"
            " AND completed_items + failed_items <= total_items",
            name="progress_bounds",
        ),
        Index(None, "status", "heartbeat_at"),
    )

    experiment_run_id: Mapped[uuid.UUID]
    idempotency_key: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(30), server_default=JobStatus.QUEUED.value)
    total_items: Mapped[int]
    completed_items: Mapped[int] = mapped_column(server_default=text("0"))
    failed_items: Mapped[int] = mapped_column(server_default=text("0"))
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    cancel_requested: Mapped[bool] = mapped_column(server_default=text("false"))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    heartbeat_at: Mapped[datetime | None]
    error: Mapped[str | None] = mapped_column(Text)


class RunOutput(ProjectOwned, Base):
    """What the application produced for one example. Saved before it is evaluated."""

    __tablename__ = "run_outputs"
    __table_args__ = (
        UniqueConstraint("experiment_run_id", "example_id"),
        _same_project("experiment_run_id", "experiment_runs"),
        _same_project("example_id", "dataset_examples"),
    )

    experiment_run_id: Mapped[uuid.UUID]
    example_id: Mapped[uuid.UUID]
    observed: Mapped[JSONObject]
    latency_ms: Mapped[float | None]
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cost_usd: Mapped[Decimal | None]


class EvaluationResultRow(ProjectOwned, Base):
    """One row per run, example and evaluator version, however often a task retries."""

    __tablename__ = "evaluation_results"
    __table_args__ = (
        UniqueConstraint(
            "experiment_run_id",
            "example_id",
            "evaluator",
            "evaluator_version",
            name="uq_evaluation_results_natural_key",
        ),
        _same_project("experiment_run_id", "experiment_runs"),
        _same_project("example_id", "dataset_examples"),
        _same_project("trace_id", "traces", ondelete="SET NULL (trace_id)"),
        CheckConstraint(_one_of("outcome", [o.value for o in Outcome]), name="outcome"),
        CheckConstraint("score >= 0 AND score <= 1", name="score_range"),
        CheckConstraint(
            "outcome IN ('PASSED', 'FAILED') OR score IS NULL", name="unmeasured_has_no_score"
        ),
        Index(None, "project_id", "evaluator", "created_at"),
    )

    experiment_run_id: Mapped[uuid.UUID]
    example_id: Mapped[uuid.UUID]
    trace_id: Mapped[uuid.UUID | None]
    evaluator: Mapped[str] = mapped_column(String(100))
    evaluator_version: Mapped[str] = mapped_column(String(50))
    outcome: Mapped[str] = mapped_column(String(20))
    score: Mapped[float | None]
    threshold: Mapped[float | None]
    explanation: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list[Any]] = mapped_column(server_default=text("'[]'::jsonb"))
    duration_ms: Mapped[float]
    error: Mapped[str | None] = mapped_column(Text)
    cost_usd: Mapped[Decimal | None]


class RegressionReport(ProjectOwned, Base):
    __tablename__ = "regression_reports"
    __table_args__ = (
        _same_project("baseline_run_id", "experiment_runs"),
        _same_project("candidate_run_id", "experiment_runs"),
        Index(None, "project_id", "created_at"),
    )

    baseline_run_id: Mapped[uuid.UUID]
    candidate_run_id: Mapped[uuid.UUID]
    passed: Mapped[bool]
    gates: Mapped[JSONObject]
    summary: Mapped[JSONObject]


class HumanFeedback(ProjectOwned, Base):
    __tablename__ = "human_feedback"
    __table_args__ = (
        _same_project("trace_id", "traces"),
        CheckConstraint("score >= 0 AND score <= 1", name="score_range"),
        Index(None, "project_id", "created_at"),
        Index(None, "trace_id"),
    )

    trace_id: Mapped[uuid.UUID]
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    label: Mapped[str] = mapped_column(String(50))
    score: Mapped[float | None]
    comment: Mapped[str] = mapped_column(Text, server_default="")
