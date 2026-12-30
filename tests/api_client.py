"""A small client for tests that use the HTTP API."""

from __future__ import annotations

from typing import Any

from traceproof_api.config import Settings

PASSWORD = "correct horse battery"


def settings(database_url: str, **extra: Any) -> Settings:
    values = {
        "database_url": database_url,
        "jwt_secret": "x" * 32,
        "auth_rate_limit_per_minute": 10_000,
    }
    return Settings(_env_file=None, **(values | extra))


class Account:
    """A registered user with one project and an API key."""

    def __init__(self, http: Any, email: str) -> None:
        self.http = http
        body = {"email": email, "name": "Test", "password": PASSWORD}
        self.tokens = http.post("/api/v1/auth/register", json=body).json()
        self.user = {"Authorization": f"Bearer {self.tokens['access_token']}"}
        self.workspace = self.get("/workspaces").json()[0]
        body = {"workspace_id": self.workspace["id"], "name": "Demo"}
        self.project = self.post("/projects", body).json()["id"]
        created = self.post(f"/projects/{self.project}/api-keys", {"name": "ci"}).json()
        self.key_id, self.key = created["id"], {"Authorization": f"Bearer {created['key']}"}

    def get(self, path: str, headers: dict | None = None, **params: Any) -> Any:
        return self.http.get(f"/api/v1{path}", headers=headers or self.user, params=params or None)

    def post(self, path: str, body: Any, headers: dict | None = None) -> Any:
        return self.http.post(f"/api/v1{path}", json=body, headers=headers or self.user)

    def send(self, *traces: dict) -> Any:
        return self.post("/traces/batch", {"traces": list(traces)}, self.key)
