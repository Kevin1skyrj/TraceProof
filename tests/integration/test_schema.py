"""Guarantees the schema makes by itself, whatever the application code does."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import pytest
from alembic import command
from sqlalchemy import Engine, create_engine, delete, func, inspect, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from traceproof_database import migrate as migrations
from traceproof_database import models as m
from traceproof_database.migrate import alembic_config

pytestmark = pytest.mark.integration
NOW = datetime(2026, 1, 1, tzinfo=UTC)


@dataclass
class Tenant:
    project: m.Project
    trace: m.Trace
    example: m.DatasetExample
    run: m.ExperimentRun


def add(db: Session, row):
    db.add(row)
    db.flush()
    return row


def trace(project: m.Project, external_id: str = "t1", **extra) -> m.Trace:
    values = {"name": "ask", "status": "ok", "started_at": NOW, "ended_at": NOW, "latency_ms": 0}
    return m.Trace(project_id=project.id, external_id=external_id, **(values | extra))


def result(tenant: Tenant, **extra) -> m.EvaluationResultRow:
    values = {
        "project_id": tenant.project.id,
        "experiment_run_id": tenant.run.id,
        "example_id": tenant.example.id,
        "trace_id": tenant.trace.id,
        "evaluator": "exact_match",
        "evaluator_version": "1",
        "outcome": "PASSED",
        "score": 1.0,
        "explanation": "",
        "duration_ms": 0,
    }
    return m.EvaluationResultRow(**(values | extra))


def make_tenant(db: Session, slug: str) -> Tenant:
    workspace = add(db, m.Workspace(name=slug, slug=slug))
    project = add(db, m.Project(workspace_id=workspace.id, name=slug, slug=slug))
    own = {"project_id": project.id}
    dataset = add(db, m.Dataset(**own, name="d"))
    version = add(
        db,
        m.DatasetVersion(
            **own, dataset_id=dataset.id, version=1, content_hash="h", example_count=1
        ),
    )
    example = add(
        db,
        m.DatasetExample(
            **own,
            dataset_version_id=version.id,
            external_id="e1",
            category="qa",
            difficulty="easy",
            split="dev",
            provenance="synthetic",
            input={},
            expected={},
        ),
    )
    experiment = add(
        db,
        m.Experiment(**own, name="x", dataset_version_id=version.id, config={}, config_hash="h"),
    )
    run = add(db, m.ExperimentRun(**own, experiment_id=experiment.id, run_number=1))
    return Tenant(project, add(db, trace(project)), example, run)


@pytest.fixture
def tenant(db: Session) -> Tenant:
    return make_tenant(db, "acme")


def test_models_match_migrations(engine: Engine, database_url: str) -> None:
    command.check(alembic_config(database_url))


def test_migrations_can_be_undone_and_repeated(server_url: str, monkeypatch) -> None:
    """Runs the command operators use, on a database of its own."""
    name = f"traceproof_migrate_{uuid.uuid4().hex}"
    admin = create_engine(server_url, isolation_level="AUTOCOMMIT")
    url = make_url(server_url).set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)

    def migrate(*arguments: str) -> set[str]:
        monkeypatch.setattr("sys.argv", ["migrate", *arguments])
        migrations.main()
        engine = create_engine(url)
        tables = set(inspect(engine).get_table_names()) - {"alembic_version"}
        engine.dispose()
        return tables

    with admin.connect() as connection:
        connection.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        created = migrate("upgrade")
        assert "traces" in created
        with pytest.raises(SystemExit):
            migrate("downgrade")  # never without a target
        assert migrate("downgrade", "base") == set()
        assert migrate("upgrade") == created
        migrate("check")
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        admin.dispose()


def test_every_foreign_key_to_a_project_row_carries_project_id(engine: Engine) -> None:
    """Catches a future table that references a tenant row by id alone."""
    inspector = inspect(engine)
    owned = {
        t
        for t in inspector.get_table_names()
        if "project_id" in {c["name"] for c in inspector.get_columns(t)}
    }
    assert len(owned) > 10
    for table in owned:
        for key in inspector.get_foreign_keys(table):
            if key["referred_table"] in owned:
                assert "project_id" in key["constrained_columns"], (table, key["name"])


def test_span_cannot_join_another_projects_trace(db: Session, tenant: Tenant) -> None:
    other = make_tenant(db, "rival")
    span = m.Span(
        project_id=other.project.id,
        trace_id=tenant.trace.id,
        external_id="s1",
        name="x",
        kind="llm",
        status="ok",
        started_at=NOW,
        ended_at=NOW,
        latency_ms=0,
    )
    with pytest.raises(IntegrityError, match="fk_spans_project_id_trace_id"):
        add(db, span)


def test_result_cannot_use_another_projects_example(db: Session, tenant: Tenant) -> None:
    other = make_tenant(db, "rival")
    with pytest.raises(IntegrityError, match="fk_evaluation_results_project_id_example_id"):
        add(db, result(tenant, example_id=other.example.id))


def test_resent_trace_is_rejected_within_a_project_only(db: Session, tenant: Tenant) -> None:
    make_tenant(db, "rival")  # reuses external id "t1", which is allowed
    with pytest.raises(IntegrityError, match="uq_traces_project_id_external_id"):
        add(db, trace(tenant.project))


def test_retried_task_cannot_duplicate_a_result(db: Session, tenant: Tenant) -> None:
    add(db, result(tenant))
    add(db, result(tenant, evaluator_version="2"))
    with pytest.raises(IntegrityError, match="uq_evaluation_results_natural_key"):
        add(db, result(tenant))


def test_unavailable_result_cannot_carry_a_score(db: Session, tenant: Tenant) -> None:
    add(db, result(tenant, outcome="UNAVAILABLE", score=None))
    with pytest.raises(IntegrityError, match="unmeasured_has_no_score"):
        add(db, result(tenant, evaluator="other", outcome="UNAVAILABLE", score=0.0))


def test_trace_cannot_end_before_it_starts(db: Session, tenant: Tenant) -> None:
    with pytest.raises(IntegrityError, match="time_order"):
        add(db, trace(tenant.project, "t2", ended_at=NOW - timedelta(seconds=1)))


def test_retention_can_delete_an_evaluated_trace(db: Session, tenant: Tenant) -> None:
    row = add(db, result(tenant))
    db.execute(delete(m.Trace).where(m.Trace.id == tenant.trace.id))
    db.refresh(row)
    assert row.trace_id is None
    assert row.project_id == tenant.project.id


def test_dataset_used_by_an_experiment_cannot_be_deleted(db: Session, tenant: Tenant) -> None:
    with pytest.raises(IntegrityError, match="fk_experiments_project_id_dataset_version_id"):
        db.execute(delete(m.Dataset).where(m.Dataset.project_id == tenant.project.id))


def test_deleting_a_project_removes_only_its_own_data(db: Session, tenant: Tenant) -> None:
    other = make_tenant(db, "rival")
    add(db, result(tenant))
    db.execute(delete(m.Project).where(m.Project.id == tenant.project.id))
    both = (tenant.project.id, other.project.id)
    for model in (m.Trace, m.Experiment, m.DatasetExample):
        owners = db.scalars(select(model.project_id).where(model.project_id.in_(both))).all()
        assert owners == [other.project.id]
    left = select(func.count()).select_from(m.EvaluationResultRow)
    assert db.scalar(left.where(m.EvaluationResultRow.project_id == tenant.project.id)) == 0
