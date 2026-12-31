"""The HTTP API against real PostgreSQL."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
import redis
from api_client import PASSWORD, Account, settings
from fastapi.testclient import TestClient
from sqlalchemy import Engine, delete, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from traceproof import TraceProof
from traceproof_api.deps import get_db
from traceproof_api.main import create_app
from traceproof_api.ratelimit import RateLimiter
from traceproof_database import models as m

pytestmark = pytest.mark.integration
T0 = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def client(database_url: str, connection) -> Iterator[TestClient]:
    app = create_app(settings(database_url))

    def shared_transaction() -> Iterator[Session]:
        with Session(
            connection, join_transaction_mode="create_savepoint", expire_on_commit=False
        ) as session:
            yield session

    app.dependency_overrides[get_db] = shared_transaction
    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def alice(client: TestClient) -> Account:
    return Account(client, "alice@example.com")


@pytest.fixture
def bob(client: TestClient) -> Account:
    return Account(client, "bob@example.com")


def span(span_id: str = "root", parent: str | None = None, **extra: Any) -> dict[str, Any]:
    times = {"started_at": T0.isoformat(), "ended_at": (T0 + timedelta(seconds=1)).isoformat()}
    return {"id": span_id, "parent_id": parent, "name": span_id, **times, **extra}


def trace(trace_id: str, *spans: dict, **extra: Any) -> dict[str, Any]:
    return {"id": trace_id, "spans": list(spans) or [span()], **extra}


# --- Authentication ----------------------------------------------------------------------


def test_login_accepts_any_email_case_and_hides_which_part_was_wrong(client, alice) -> None:
    def login(email: str, password: str) -> Any:
        body = {"email": email, "password": password}
        return client.post("/api/v1/auth/login", json=body)

    assert login("ALICE@example.com", PASSWORD).status_code == 200
    wrong, unknown = login("alice@example.com", "nope"), login("nobody@example.com", "nope")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["message"] == unknown.json()["error"]["message"]


def test_duplicate_email_is_a_conflict(client, alice) -> None:
    body = {"email": "Alice@Example.com", "name": "x", "password": PASSWORD}
    response = client.post("/api/v1/auth/register", json=body)
    assert (response.status_code, response.json()["error"]["code"]) == (409, "email_taken")


def test_reusing_a_refresh_token_ends_the_session(client, alice) -> None:
    def refresh(token: str) -> Any:
        return client.post("/api/v1/auth/refresh", json={"refresh_token": token})

    first = alice.tokens["refresh_token"]
    second = refresh(first).json()["refresh_token"]
    assert refresh(first).status_code == 401
    assert refresh(second).status_code == 401


def test_a_deactivated_user_cannot_renew_a_session(client, db, alice) -> None:
    db.query(m.User).filter_by(email="alice@example.com").update({"is_active": False})
    db.commit()
    body = {"refresh_token": alice.tokens["refresh_token"]}
    assert client.post("/api/v1/auth/refresh", json=body).status_code == 401
    assert alice.get("/projects").status_code == 401


def test_project_names_are_unique_within_a_workspace_only(alice) -> None:
    body = {"workspace_id": alice.workspace["id"], "name": "Demo"}
    again = alice.post("/projects", body)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "project_exists")
    other = alice.post("/workspaces", {"name": "Second"}).json()
    created = alice.post("/projects", {**body, "workspace_id": other["id"]})
    assert created.status_code == 201
    listed = alice.get("/projects", workspace_id=other["id"]).json()
    assert [p["id"] for p in listed["items"]] == [created.json()["id"]]


def test_renaming_a_project_keeps_its_slug_and_is_audited(client, db, alice) -> None:
    path = f"/api/v1/projects/{alice.project}"
    renamed = client.patch(path, json={"name": "New name"}, headers=alice.user).json()
    assert (renamed["name"], renamed["slug"]) == ("New name", "demo")
    assert db.query(m.AuditEvent).filter_by(action="project.update").count() == 1


@pytest.mark.parametrize("header", [None, "Bearer nonsense", "Bearer tp_nonsense", "Basic eDp5"])
def test_bad_credentials_are_rejected(client, header) -> None:
    headers = {"Authorization": header} if header else {}
    assert client.get("/api/v1/projects", headers=headers).status_code == 401


def test_validation_errors_do_not_echo_the_password(client) -> None:
    body = {"email": "a@b.co", "name": "x", "password": "hunter2"}
    response = client.post("/api/v1/auth/register", json=body)
    assert response.status_code == 422
    assert "hunter2" not in response.text


def test_secrets_are_not_stored_in_plain_text(db, alice) -> None:
    key = db.scalars(select(m.ApiKey)).one()
    assert alice.key["Authorization"].removeprefix("Bearer ") not in (key.key_hash, key.prefix)
    assert PASSWORD not in db.scalars(select(m.User.password_hash)).one()


# --- Isolation and roles -----------------------------------------------------------------


def test_other_tenants_data_looks_like_it_does_not_exist(alice, bob) -> None:
    alice.send(trace("t1"))
    [stored] = alice.get("/traces", project_id=alice.project).json()["items"]
    paths = [
        f"/projects/{alice.project}",
        f"/projects/{alice.project}/api-keys",
        f"/traces/{stored['id']}",
        f"/traces/{stored['id']}/spans",
        f"/traces?project_id={alice.project}",
    ]
    for path in paths:
        assert bob.get(path).status_code == 404, path
        if "api-keys" not in path:
            assert bob.get(path, bob.key).status_code == 404, path
            assert alice.get(path).status_code == 200, path
    body = {"workspace_id": alice.workspace["id"], "name": "Intruder"}
    assert bob.post("/projects", body).status_code == 404
    url = f"/api/v1/projects/{alice.project}"
    assert bob.http.delete(url, headers=bob.user).status_code == 404
    assert bob.http.patch(url, headers=bob.user, json={"name": "x"}).status_code == 404
    write = bob.post(f"/traces?project_id={alice.project}", trace("t2"), bob.key)
    assert write.status_code == 404
    assert bob.get("/projects").json()["total"] == 1


def test_viewers_can_read_but_not_write(db, alice, bob) -> None:
    bob_id = db.scalar(select(m.User.id).where(m.User.email == "bob@example.com"))
    workspace_id = uuid.UUID(alice.workspace["id"])
    db.add(m.WorkspaceMembership(workspace_id=workspace_id, user_id=bob_id, role="viewer"))
    db.commit()
    assert bob.get(f"/projects/{alice.project}").status_code == 200
    assert bob.post(f"/traces?project_id={alice.project}", trace("t")).status_code == 403
    assert bob.get(f"/projects/{alice.project}/api-keys").status_code == 403
    url = f"/api/v1/projects/{alice.project}"
    assert bob.http.delete(url, headers=bob.user).status_code == 403


def test_api_keys_cannot_manage_projects(alice) -> None:
    assert alice.get("/projects", alice.key).status_code == 403
    path = f"/projects/{alice.project}/api-keys"
    assert alice.post(path, {"name": "x"}, alice.key).status_code == 403


def test_revoked_and_expired_keys_stop_working(alice) -> None:
    path = f"/projects/{alice.project}/api-keys"
    old = alice.post(path, {"name": "old", "expires_at": T0.isoformat()}).json()["key"]
    assert alice.get("/traces", {"Authorization": f"Bearer {old}"}).status_code == 401
    assert alice.send(trace("t1")).status_code == 200
    url = f"/api/v1{path}/{alice.key_id}"
    assert alice.http.delete(url, headers=alice.user).status_code == 204
    assert alice.send(trace("t2")).status_code == 401


def test_deleting_a_project_leaves_an_audit_record(db, alice) -> None:
    url = f"/api/v1/projects/{alice.project}"
    assert alice.http.delete(url, headers=alice.user).status_code == 204
    assert alice.get(f"/projects/{alice.project}").status_code == 404
    event = db.scalars(select(m.AuditEvent).where(m.AuditEvent.action == "project.delete")).one()
    assert event.target_id == alice.project
    assert event.request_id


# --- Ingestion ---------------------------------------------------------------------------


def test_resending_a_batch_stores_each_trace_once(db, alice) -> None:
    batch = [trace("a", span(), span("child", "root")), trace("b")]
    first, second = alice.send(*batch).json(), alice.send(*batch, trace("c")).json()
    assert (first["accepted"], first["duplicates"]) == (2, 0)
    assert (second["accepted"], second["duplicates"]) == (1, 2)
    assert db.scalar(select(func.count()).select_from(m.Span)) == 4


def test_one_invalid_trace_does_not_discard_the_batch(alice) -> None:
    cycle = trace("cycle", span(), span("x", "y"), span("y", "x"))
    backwards = trace("late", span(ended_at="2020-01-01T00:00:00Z"))
    body = alice.send(cycle, trace("good"), backwards, {"id": 5}, trace("two", span(), span("b")))
    result = body.json()
    assert result["accepted"] == 1
    assert [r["index"] for r in result["rejected"]] == [0, 2, 3, 4]
    assert "cycle" in result["rejected"][0]["reason"]


def test_span_with_a_missing_parent_is_kept_under_the_root(alice) -> None:
    alice.send(trace("t", span(), span("orphan", "gone")))
    [stored] = alice.get("/traces", alice.key).json()["items"]
    spans = {s["name"]: s for s in alice.get(f"/traces/{stored['id']}/spans").json()}
    assert spans["orphan"]["parent_external_id"] == "root"
    assert spans["orphan"]["attributes"]["traceproof.missing_parent"] == "gone"


def test_characters_postgres_cannot_store_are_replaced(alice) -> None:
    bad = trace("t", span(input={"a\x00": ["b\x00"]}, error_message="c\x00"))
    assert alice.send(bad).json()["accepted"] == 1


def test_usage_and_cost_totals(db, alice) -> None:
    db.add(
        m.Model(
            workspace_id=uuid.UUID(alice.workspace["id"]),
            provider="local",
            name="m1",
            input_usd_per_million=Decimal(3),
            output_usd_per_million=Decimal(15),
        )
    )
    db.commit()
    priced = {"kind": "llm", "provider": "local", "model": "m1"}
    known = span("a", "root", **priced, input_tokens=2_000, output_tokens=500)
    alice.send(
        trace(
            "known",
            span(),
            known,
            span("b", "root", kind="llm", input_tokens=1, output_tokens=1, estimated_cost_usd=0.5),
        ),
        trace("partial", span(), known, span("b", "root", **priced)),
        trace("unpriced", span("root", kind="llm", input_tokens=5, output_tokens=5)),
    )
    items = alice.get("/traces", alice.key).json()["items"]
    stored = {t["external_id"]: t for t in items}
    assert stored["known"]["input_tokens"] == 2_001
    assert stored["known"]["estimated_cost_usd"] == pytest.approx(0.5135)
    assert stored["known"]["latency_ms"] == 1000
    # One call did not report usage, so the total is unknown and not understated.
    assert stored["partial"]["input_tokens"] is None
    assert stored["partial"]["estimated_cost_usd"] is None
    assert stored["unpriced"]["input_tokens"] == 5
    assert stored["unpriced"]["estimated_cost_usd"] is None


def test_concurrent_resends_do_not_duplicate_or_deadlock(engine: Engine, database_url) -> None:
    """Uses separate connections, so it cleans up after itself."""
    app = create_app(settings(database_url))
    email = f"{uuid.uuid4().hex}@example.com"
    with TestClient(app) as http:
        account = Account(http, email)
        batch = [trace(f"t{i}", span(), span("c", "root"), session_id=f"s{i}") for i in range(20)]
        try:
            with ThreadPoolExecutor(8) as pool:
                orders = [batch if i % 2 else batch[::-1] for i in range(16)]
                replies = list(pool.map(lambda b: account.send(*b), orders))
            assert {r.status_code for r in replies} == {200}
            assert sum(r.json()["accepted"] for r in replies) == 20
            with Session(engine) as db:
                spans = select(func.count()).select_from(m.Span)
                own = m.Span.project_id == uuid.UUID(account.project)
                assert db.scalar(spans.where(own)) == 40
        finally:
            with Session(engine) as db:
                workspace_id = uuid.UUID(account.workspace["id"])
                db.execute(delete(m.Workspace).where(m.Workspace.id == workspace_id))
                db.execute(delete(m.User).where(m.User.email == email))
                db.commit()


def test_sdk_traces_arrive_intact(alice) -> None:
    def forward(request: httpx.Request) -> httpx.Response:
        reply = alice.http.post(
            request.url.path, content=request.content, headers=dict(request.headers)
        )
        return httpx.Response(reply.status_code, content=reply.content)

    key = alice.key["Authorization"].removeprefix("Bearer ")
    sdk = TraceProof(key, "demo", transport=httpx.MockTransport(forward))

    @sdk.trace(name="ask", session_id="s1", tags=["sdk"], metadata={"build": 7})
    def ask(question: str) -> str:
        with sdk.span("retrieve", kind="retrieval", input={"q": question}):
            pass
        with sdk.span("generate", kind="llm") as call:
            call.set_model("m1", provider="local", parameters={"temperature": 0})
            call.set_usage(input_tokens=12, output_tokens=3)
        return "42"

    ask("why?")
    assert sdk.shutdown(10)
    assert (sdk.stats.exported, sdk.stats.dropped_failed) == (1, 0)
    [stored] = alice.get("/traces", alice.key, tag="sdk").json()["items"]
    detail = alice.get(f"/traces/{stored['id']}").json()
    assert (detail["name"], detail["input"], detail["output"]) == (
        "ask",
        {"question": "why?"},
        "42",
    )
    assert (detail["input_tokens"], detail["attributes"]) == (12, {"build": 7})
    spans = {s["name"]: s for s in alice.get(f"/traces/{stored['id']}/spans").json()}
    assert spans["generate"]["parent_external_id"] == spans["ask"]["external_id"]
    assert spans["generate"]["model_parameters"] == {"temperature": 0}


# --- Queries -----------------------------------------------------------------------------


@pytest.mark.parametrize("sort", ["-started_at", "started_at", "-latency_ms", "latency_ms"])
def test_pages_cover_every_trace_once_despite_ties(alice, sort) -> None:
    def at(i: int) -> dict[str, str]:
        start = T0 + timedelta(minutes=i // 3)
        end = start + timedelta(seconds=i // 3)
        return {"started_at": start.isoformat(), "ended_at": end.isoformat()}

    alice.send(*(trace(f"t{i}", span(**at(i))) for i in range(11)))
    seen, cursor = [], None
    while True:
        params = {"sort": sort, "limit": 4} | ({"cursor": cursor} if cursor else {})
        page = alice.get("/traces", alice.key, **params).json()
        seen += page["items"]
        if not (cursor := page["next_cursor"]):
            break
    assert len(seen) == len({t["id"] for t in seen}) == 11
    values = [t[sort.removeprefix("-")] for t in seen]
    assert values == sorted(values, reverse=sort.startswith("-"))


def test_filters(alice) -> None:
    alice.send(
        trace("a", span(name="100% sure", status="error"), tags=["x"], user_id="u1"),
        trace("b", span(name="100 sure"), tags=["y"]),
    )

    def found(**params: Any) -> list[str]:
        items = alice.get("/traces", alice.key, **params).json()["items"]
        return sorted(t["external_id"] for t in items)

    assert found(q="100%") == ["a"]  # a literal percent sign, not a wildcard
    assert found(status="error") == found(tag="x") == found(user_id="u1") == ["a"]
    assert found(q="b") == ["b"]
    assert found(started_before=T0.isoformat()) == []
    assert found(min_latency_ms=1000) == ["a", "b"]


@pytest.mark.parametrize("cursor", ["garbage", "e30=", "WzFd", "bnVsbA=="])
def test_bad_cursors_are_client_errors(alice, cursor) -> None:
    response = alice.get("/traces", alice.key, cursor=cursor)
    assert (response.status_code, response.json()["error"]["code"]) == (400, "invalid_cursor")


# --- Cross-cutting -----------------------------------------------------------------------


def test_request_ids_are_echoed_only_when_safe(client) -> None:
    def request_id(value: str) -> str:
        headers = {"X-Request-ID": value}
        return client.get("/health/live", headers=headers).headers["x-request-id"]

    assert request_id("abc-123") == "abc-123"
    assert request_id("bad id!") != "bad id!"
    missing = client.get("/nope")
    assert missing.json()["error"]["request_id"] == missing.headers["x-request-id"]


def test_oversized_bodies_are_refused_with_or_without_a_length(database_url) -> None:
    with TestClient(create_app(settings(database_url, max_body_bytes=100))) as http:
        url = "/api/v1/auth/login"
        assert http.post(url, content=b"x" * 101).status_code == 413
        assert http.post(url, content=(b"x" * 60 for _ in range(3))).status_code == 413
        assert http.post(url, content=(b"{" for _ in range(3))).status_code == 422


def test_registration_can_be_closed(database_url, engine) -> None:
    app = create_app(settings(database_url, allow_registration=False))
    body = {"email": "new@example.com", "name": "New", "password": PASSWORD}
    with TestClient(app) as http:
        answer = http.post("/api/v1/auth/register", json=body)
    assert (answer.status_code, answer.json()["error"]["code"]) == (403, "registration_closed")


def test_values_that_json_lacks_are_kept_as_text(alice) -> None:
    body = json.dumps({"traces": [trace("t1", span(input={"score": float("nan")}))]})
    headers = alice.key | {"Content-Type": "application/json"}
    assert alice.http.post("/api/v1/traces/batch", content=body, headers=headers).json()["accepted"]
    trace_id = alice.get("/traces", alice.key).json()["items"][0]["id"]
    assert alice.get(f"/traces/{trace_id}").json()["input"] == {"score": "nan"}


def test_database_errors_do_not_reveal_stored_text(database_url) -> None:
    app = create_app(settings(database_url))
    with app.state.session_factory() as db, pytest.raises(DBAPIError) as error:
        db.execute(text("SELECT CAST(:prompt AS integer)"), {"prompt": "private prompt"})
    assert "[SQL parameters hidden" in str(error.value)


def test_invented_methods_share_one_metric_label(client) -> None:
    for name in ("ZZTOP", "ZZTOPPED"):
        client.request(name, "/api/v1/traces")
    metrics = client.get("/metrics").text
    assert 'method="OTHER"' in metrics and "ZZTOP" not in metrics


def test_auth_attempts_are_limited(database_url) -> None:
    app = create_app(settings(database_url, auth_rate_limit_per_minute=3))
    app.state.rate_limiter.retry_after = _frozen_window(app.state.rate_limiter)
    body = {"email": "a@b.co", "password": "x"}
    with TestClient(app) as http:
        replies = [http.post("/api/v1/auth/login", json=body) for _ in range(4)]
    assert [r.status_code for r in replies] == [401, 401, 401, 429]
    assert int(replies[-1].headers["retry-after"]) >= 1


def test_limits_follow_the_account_and_spare_signed_in_users(database_url) -> None:
    app = create_app(settings(database_url, auth_rate_limit_per_minute=3))
    app.state.rate_limiter.retry_after = _frozen_window(app.state.rate_limiter)
    url, guess = "/api/v1/auth/login", {"email": "victim@b.co", "password": "x"}
    replies = [
        TestClient(app, client=(f"10.0.0.{i}", 1)).post(url, json=guess).status_code
        for i in range(4)
    ]
    assert replies == [401, 401, 401, 429]
    # A web server sends everyone's requests from one address.
    with TestClient(app, client=("10.0.1.1", 1)) as web:
        body = {"email": f"{uuid.uuid4().hex}@b.co", "name": "A", "password": PASSWORD}
        tokens = web.post("/api/v1/auth/register", json=body).json()
        me = {"Authorization": f"Bearer {tokens['access_token']}"}
        assert {web.get("/api/v1/auth/me", headers=me).status_code for _ in range(9)} == {200}


def _frozen_window(limiter: RateLimiter):
    """Keep the test inside one window, whenever it happens to run."""
    return lambda key, limit: None if limiter._count(key, 1) <= limit else 60


def test_rate_limits_still_apply_when_redis_is_down() -> None:
    unreachable = redis.Redis(port=1, socket_connect_timeout=0.05, retry=None)
    limiter = RateLimiter(unreachable)
    assert [limiter._count("k", 1) for _ in range(3)] == [1, 2, 3]


def test_health_and_metrics(client, alice) -> None:
    alice.send(trace("t"))
    assert client.get("/health/ready").status_code == 200
    metrics = client.get("/metrics").text
    assert 'route="/api/v1/traces/batch"' in metrics
    assert alice.project not in metrics
