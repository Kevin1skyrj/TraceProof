"""Calls to a TraceProof server.

The server and the project's key come from ``TRACEPROOF_ENDPOINT`` and ``TRACEPROOF_API_KEY``.
The key is not a command line option, because those end up in shell history and process lists.
"""

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from typing import Any, Self

import httpx

from traceproof_core.datasets import Example
from traceproof_evaluators.runner import TargetOutput

PAGE = 200
UNFINISHED = {"QUEUED", "RUNNING"}


class ServerError(ValueError):
    pass


class Server:
    def __init__(
        self,
        env: Mapping[str, str] = os.environ,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        key = env.get("TRACEPROOF_API_KEY")
        if not key:
            raise ServerError("Set TRACEPROOF_API_KEY to a project API key")
        endpoint = env.get("TRACEPROOF_ENDPOINT", "http://localhost:8000").rstrip("/")
        self._http = httpx.Client(
            base_url=f"{endpoint}/api/v1",
            headers={"Authorization": f"Bearer {key}"},
            timeout=60,
            transport=transport,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    def call(self, method: str, path: str, **kwargs: Any) -> Any:
        try:
            response = self._http.request(method, path, **kwargs)
            body = response.json()
        except httpx.HTTPError as exc:
            raise ServerError(f"{self._http.base_url}: {exc or type(exc).__name__}") from None
        except ValueError:
            raise ServerError(f"{path}: HTTP {response.status_code} without JSON") from None
        if response.is_success:
            return body
        error = body.get("error", {}) if isinstance(body, dict) else {}
        details = "; ".join(
            f"{'.'.join(map(str, d['loc']))}: {d['message']}" for d in error.get("details") or []
        )
        message = error.get("message", f"HTTP {response.status_code}")
        raise ServerError(f"{message} ({details})" if details else message)

    def import_dataset(self, name: str, content: bytes) -> Any:
        return self.call("POST", "/datasets/import", files={"file": content}, data={"name": name})

    def find_dataset(self, name: str) -> Any | None:
        offset = 0
        while True:
            params = {"limit": PAGE, "offset": offset}
            page = self.call("GET", "/datasets", params=params)
            for item in page["items"]:
                if item["name"] == name:
                    return item
            offset += PAGE
            if offset >= page["total"]:
                return None

    def examples(self, experiment_id: str) -> list[Example]:
        found: list[Example] = []
        while True:
            params = {"limit": PAGE, "offset": len(found)}
            page = self.call("GET", f"/experiments/{experiment_id}/examples", params=params)
            found += [Example.model_validate(e) for e in page["items"]]
            if len(found) >= page["total"] or not page["items"]:
                return found

    def start(
        self, experiment_id: str, outputs: dict[str, TargetOutput] | None, key: str | None
    ) -> Any:
        body: dict[str, Any] = {"idempotency_key": key}
        if outputs is not None:
            body["outputs"] = {k: v.model_dump(mode="json") for k, v in outputs.items()}
        return self.call("POST", f"/experiments/{experiment_id}/run", json=body)

    def wait(self, job: Any, timeout: float, interval: float = 1.0) -> Any:
        deadline = time.monotonic() + timeout
        while job["status"] in UNFINISHED:
            if time.monotonic() > deadline:
                raise ServerError(f"The run did not finish within {timeout:g} seconds")
            time.sleep(interval)
            job = self.call("GET", f"/evaluations/{job['id']}", params={"limit": 1})
        return job
