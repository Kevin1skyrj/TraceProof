"""Analytics, members, prices, sessions and feedback."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from api_client import Account, settings
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session, sessionmaker

from traceproof_api.main import create_app
from traceproof_database import models as m
from traceproof_worker.app import purge_traces

pytestmark = pytest.mark.integration
NOW = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(hours=2)


@pytest.fixture
def http(database_url: str, engine: Engine) -> Iterator[TestClient]:
    with TestClient(create_app(settings(database_url)), raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def alice(http: TestClient) -> Account:
    return account(http)


@pytest.fixture
def bob(http: TestClient) -> Account:
    return account(http)


def account(http: TestClient) -> Account:
    made = Account(http, f"{uuid.uuid4().hex}@example.com")
    made.id = made.get("/auth/me").json()["id"]
    made.email = made.get("/auth/me").json()["email"]
    return made


def ok(response: Any, status: int = 200) -> Any:
    assert response.status_code == status, response.text
    return response.json() if response.content else None


def call(method: str, who: Account, path: str, body: Any = None) -> Any:
    return who.http.request(method, f"/api/v1{path}", json=body, headers=who.user)


def step(name: str, ms: int, at: datetime, parent: str | None = "root", **extra: Any) -> dict:
    ended = at + timedelta(milliseconds=ms)
    times = {"started_at": at.isoformat(), "ended_at": ended.isoformat()}
    return {"id": name, "parent_id": parent, "name": name, **times, **extra}


def llm(ms: int, at: datetime, **extra: Any) -> dict:
    return step("answer", ms, at, kind="llm", provider="acme", model="small", **extra)


def trace(ms: int, at: datetime = NOW, *steps: dict, **extra: Any) -> dict:
    status = extra.pop("status", "ok")
    root = step("root", ms, at, None, kind="chain", status=status)
    return {"id": uuid.uuid4().hex, "spans": [root, *steps], **extra}


# --- Analytics -----------------------------------------------------------------------------


def test_overview_matches_hand_computed_values(alice, bob):
    traces = [trace(ms) for ms in range(100, 2_100, 100)]  # 100, 200, ... 2000
    traces += [
        trace(
            50,
            NOW,
            llm(
                40,
                NOW,
                input_tokens=10,
                output_tokens=5,
                estimated_cost_usd=0.25,
                time_to_first_token_ms=12,
            ),
        ),
        trace(60, NOW, llm(40, NOW), status="error"),
    ]
    ok(alice.send(*traces))
    ok(bob.send(trace(9_999)))
    ok(alice.send(trace(9_999, NOW - timedelta(days=30))))
    shown = ok(alice.get("/analytics/overview", project_id=alice.project))
    assert (shown["requests"], shown["errors"]) == (22, 1)
    # 22 sorted values: 50, 60, 100, 200 ... Nearest rank picks the 11th, 21st and 22nd.
    ranks = (shown["latency_p50_ms"], shown["latency_p95_ms"], shown["latency_p99_ms"])
    assert ranks == (900, 1_900, 2_000)
    assert (shown["input_tokens"], shown["tokens_unknown"]) == (10, 21)
    assert (shown["estimated_cost_usd"], shown["cost_unknown"]) == (0.25, 21)
    assert shown["ttft_p50_ms"] == 12
    assert [(p["requests"], p["errors"]) for p in shown["series"]] == [(22, 1)]


def test_an_empty_project_has_unknown_latency_not_zero(alice):
    shown = ok(alice.get("/analytics/overview", project_id=alice.project))
    assert (shown["requests"], shown["latency_p95_ms"], shown["series"]) == (0, None, [])
    for name in ("latency", "cost", "quality", "failures"):
        ok(alice.get(f"/analytics/{name}", project_id=alice.project))


def test_the_window_is_validated(alice):
    for start, end in ((NOW, NOW), (NOW - timedelta(days=400), NOW)):
        window = {"start": start.isoformat(), "end": end.isoformat()}
        shown = alice.get("/analytics/cost", project_id=alice.project, **window)
        assert shown.status_code == 422
    early = alice.get("/analytics/cost", project_id=alice.project, end="0001-01-02T00:00:00Z")
    assert early.status_code == 422


def test_failures_and_tools_are_grouped(alice):
    def tool(name: str, **extra: Any) -> dict:
        return step(name, 10, NOW, kind="tool", **extra)

    broken = {"status": "error", "error_type": "Timeout"}
    first, last = trace(20, NOW, tool("search", **broken)), trace(20, NOW, tool("search"))
    newer = trace(20, NOW + timedelta(minutes=1), tool("lookup"))
    newer["spans"].append(step("search", 10, NOW + timedelta(minutes=1), kind="tool", **broken))
    ok(alice.send(first, last, newer))
    shown = ok(alice.get("/analytics/failures", project_id=alice.project))
    (group,) = shown["errors"]
    assert (group["error_type"], group["name"], group["count"]) == ("Timeout", "search", 2)
    example = ok(alice.get(f"/traces/{group['trace_id']}"))
    assert example["external_id"] == newer["id"]
    tools = {t["name"]: (t["calls"], t["errors"]) for t in shown["tools"]}
    assert tools == {"search": (3, 2), "lookup": (1, 0)}
    steps = ok(alice.get("/analytics/latency", project_id=alice.project))["steps"]
    assert ("tool", "search", 3) in [(s["kind"], s["name"], s["calls"]) for s in steps]


def test_cost_history_survives_retention(alice, engine):
    old = NOW - timedelta(days=40)
    ok(
        alice.send(
            trace(50, old, llm(40, old, input_tokens=10, output_tokens=2, estimated_cost_usd=0.5)),
            trace(50, old, llm(40, old, input_tokens=7)),
            trace(50, NOW, llm(40, NOW, input_tokens=1, output_tokens=1, estimated_cost_usd=0.25)),
        )
    )
    window = {"start": (NOW - timedelta(days=60)).isoformat(), "project_id": alice.project}

    def cost() -> Any:
        shown = ok(alice.get("/analytics/cost", **window))
        return shown, [
            {k: v for k, v in row.items() if not k.endswith("_ms")} for row in shown["models"]
        ]

    before, totals = cost()
    assert totals == [
        {
            "provider": "acme",
            "model": "small",
            "requests": 3,
            "errors": 0,
            "input_tokens": 18,
            "output_tokens": 3,
            "tokens_unknown": 1,
            "estimated_cost_usd": 0.75,
            "cost_unknown": 1,
        }
    ]
    sessions = sessionmaker(engine, expire_on_commit=False)
    for _ in range(2):  # the second purge must change nothing
        with sessions() as db:
            purge_traces(db, datetime.now(UTC))
        after, kept = cost()
        assert kept == totals
        assert after["series"] == before["series"]
    assert len(ok(alice.get("/traces", project_id=alice.project))["items"]) == 1


# --- Sessions and feedback -----------------------------------------------------------------


def test_sessions_are_summarised(alice, bob):
    later = NOW + timedelta(minutes=5)
    ok(
        alice.send(
            trace(10, NOW, session_id="chat-1", user_id="u1"),
            trace(10, later, session_id="chat-1", user_id="u1", status="error"),
            trace(10, NOW, session_id="chat_2"),
        )
    )
    shown = ok(alice.get("/sessions", project_id=alice.project))
    first = shown["items"][0]
    assert shown["total"] == 2
    assert (first["external_id"], first["traces"], first["errors"]) == ("chat-1", 2, 1)
    assert datetime.fromisoformat(first["last_at"]) == later
    # An underscore is a wildcard in LIKE and must not act as one here.
    assert ok(alice.get("/sessions", project_id=alice.project, q="chat_"))["total"] == 1
    assert bob.get("/sessions", project_id=alice.project).status_code == 404


def test_feedback_from_people_and_from_applications(alice, bob):
    sent = trace(10)
    ok(alice.send(sent))
    trace_id = ok(alice.get("/traces", project_id=alice.project))["items"][0]["id"]
    body = {"trace_id": trace_id, "label": "correct", "score": 1, "comment": "checked"}
    by_user = ok(alice.post(f"/feedback?project_id={alice.project}", body), 201)
    assert by_user["author"] == "Test"
    body = {"trace_id": sent["id"], "label": "thumbs_down"}
    by_app = ok(alice.post("/feedback", body, alice.key), 201)
    assert (by_app["author"], by_app["trace_id"]) == (None, trace_id)
    listed = ok(alice.get("/feedback", project_id=alice.project, label="correct"))
    assert [f["comment"] for f in listed["items"]] == ["checked"]
    quality = ok(alice.get("/analytics/quality", project_id=alice.project))
    assert {f["label"]: f["count"] for f in quality["feedback"]} == {"correct": 1, "thumbs_down": 1}
    # Bob knows the id but may only attach feedback to traces of his own project.
    for target in (trace_id, sent["id"]):
        body = {"trace_id": target, "label": "x"}
        assert bob.post("/feedback", body, bob.key).status_code == 404


# --- Workspace settings --------------------------------------------------------------------


def test_roles_limit_who_can_change_members(alice, bob, http):
    base = f"/workspaces/{alice.workspace['id']}"
    assert call("GET", bob, f"{base}/members").status_code == 404
    ok(call("POST", alice, f"{base}/members", {"email": bob.email, "role": "admin"}), 201)
    assert call("GET", bob, f"{base}/members").status_code == 200
    again = call("POST", alice, f"{base}/members", {"email": bob.email, "role": "viewer"})
    assert again.status_code == 409
    carol = account(http)
    # An admin can add members, but can neither create owners nor touch one.
    owner = {"email": carol.email, "role": "owner"}
    assert call("POST", bob, f"{base}/members", owner).status_code == 403
    assert call("PATCH", bob, f"{base}/members/{bob.id}", {"role": "owner"}).status_code == 403
    assert call("DELETE", bob, f"{base}/members/{alice.id}").status_code == 403
    ok(call("POST", bob, f"{base}/members", owner | {"role": "viewer"}), 201)
    assert call("DELETE", carol, f"{base}/members/{bob.id}").status_code == 403
    # The last owner cannot leave.
    for method, body in (("DELETE", None), ("PATCH", {"role": "viewer"})):
        refused = call(method, alice, f"{base}/members/{alice.id}", body)
        assert refused.json()["error"]["code"] == "last_owner"
    ok(call("DELETE", alice, f"{base}/members/{bob.id}"), 204)
    assert call("GET", bob, f"{base}/members").status_code == 404
    actions = [e["action"] for e in ok(call("GET", alice, f"{base}/audit-events"))["items"]]
    assert actions[0] == "member.remove"
    assert "member.add.admin" in actions


def test_prices_apply_to_new_traces_only(alice, bob):
    base = f"/workspaces/{alice.workspace['id']}"
    usage = {"input_tokens": 1_000_000, "output_tokens": 0}
    ok(alice.send(trace(10, NOW, llm(5, NOW, **usage))))
    price = {
        "provider": "acme",
        "name": "small",
        "input_usd_per_million": 3,
        "price_source": "test value",
    }
    assert call("PUT", bob, f"{base}/models", price).status_code == 404
    first = ok(call("PUT", alice, f"{base}/models", price))
    changed = ok(call("PUT", alice, f"{base}/models", price | {"input_usd_per_million": 2}))
    assert (changed["id"], changed["input_usd_per_million"]) == (first["id"], 2)
    ok(alice.send(trace(10, NOW, llm(5, NOW, **usage))))
    traces = ok(alice.get("/traces", project_id=alice.project))["items"]
    assert sorted((t["estimated_cost_usd"] for t in traces), key=str) == [2.0, None]
    assert call("DELETE", bob, f"{base}/models/{first['id']}").status_code == 404
    ok(call("DELETE", alice, f"{base}/models/{first['id']}"), 204)
    assert ok(call("GET", alice, f"{base}/models")) == []


def test_settings_and_provider_limits(alice, bob):
    base = f"/workspaces/{alice.workspace['id']}"
    assert (
        ok(call("PATCH", alice, base, {"trace_retention_days": 90}))["trace_retention_days"] == 90
    )
    assert call("PATCH", alice, base, {"trace_retention_days": 0}).status_code == 422
    assert call("PATCH", bob, base, {"name": "mine"}).status_code == 404
    for limit in (2, 8):
        ok(call("PUT", alice, f"{base}/provider-limits/openai", {"max_concurrency": limit}))
    limits = ok(call("GET", alice, f"{base}/provider-limits"))
    assert limits == [{"provider": "openai", "max_concurrency": 8}]


def test_logout_ends_the_whole_session(alice):
    first = alice.tokens["refresh_token"]
    second = ok(alice.post("/auth/refresh", {"refresh_token": first}))["refresh_token"]
    ok(alice.post("/auth/logout", {"refresh_token": second}), 204)
    assert alice.post("/auth/refresh", {"refresh_token": second}).status_code == 401
    ok(alice.post("/auth/logout", {"refresh_token": "unknown"}), 204)


def test_every_route_needs_a_caller(http):
    """New routes are covered as soon as they are added."""
    public = {"/auth/register", "/auth/login", "/auth/refresh", "/auth/logout"}
    checked = 0
    for path, methods in http.get("/openapi.json").json()["paths"].items():
        short = path.removeprefix("/api/v1")
        if not path.startswith("/api/v1") or short in public:
            continue
        for method in methods:
            url = path
            while "{" in url:
                start, end = url.index("{"), url.index("}")
                url = url[:start] + str(uuid.uuid4()) + url[end + 1 :]
            assert http.request(method, url).status_code == 401, (method, path)
            checked += 1
    assert checked > 45


def test_usage_rows_belong_to_their_project(alice, engine):
    with Session(engine) as db:
        rows = db.scalars(select(m.UsageMetric.project_id).distinct())
        assert uuid.UUID(alice.project) not in set(rows)
