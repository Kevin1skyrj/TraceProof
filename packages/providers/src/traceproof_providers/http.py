"""HTTP behaviour shared by every hosted adapter: timeouts, retries and error mapping."""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from typing import Any, Self

import httpx

from traceproof_providers.errors import (
    AuthenticationFailed,
    InvalidRequest,
    InvalidResponse,
    ProviderError,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
)

MAX_BACKOFF_SECONDS = 30.0


class HttpProvider:
    """Retries briefly in place. Longer waits belong to the job queue, not to a worker slot."""

    name = "http"

    def __init__(
        self,
        base_url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        # Redirects stay off, so credentials are never forwarded to another host.
        self._http = httpx.Client(
            base_url=base_url, headers=headers, timeout=timeout, transport=transport
        )
        self._max_retries = max_retries
        self._sleep = sleep

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def _post(self, path: str, body: dict[str, Any]) -> tuple[dict[str, Any], float]:
        """Returns the JSON object and the latency of the attempt that succeeded."""
        for attempt in range(self._max_retries + 1):
            started = time.perf_counter()
            try:
                data = self._attempt(path, body)
                return data, (time.perf_counter() - started) * 1_000
            except ProviderError as exc:
                if not exc.retryable or attempt == self._max_retries:
                    raise
                wait = random.uniform(0, 0.5 * 2**attempt)  # noqa: S311
                if isinstance(exc, RateLimited) and exc.retry_after is not None:
                    if exc.retry_after > MAX_BACKOFF_SECONDS:
                        raise
                    wait = exc.retry_after
                self._sleep(wait)
        raise AssertionError("unreachable")

    def _attempt(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self._http.post(path, json=body)
        except httpx.TimeoutException as exc:
            raise ProviderTimeout(f"{self.name}: {type(exc).__name__}") from exc
        except httpx.TransportError as exc:
            raise ProviderUnavailable(f"{self.name}: {type(exc).__name__}") from exc
        if not response.is_success:
            raise self._error(response)
        try:
            data = response.json()
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise InvalidResponse(f"{self.name}: the response is not a JSON object")
        return data

    def _error(self, response: httpx.Response) -> ProviderError:
        status = response.status_code
        # Results are shown to everyone in a workspace, and these replies are about the
        # operator's account or network. Only complaints about the request itself are kept.
        message = f"{self.name}: HTTP {status}"
        if status == 429:
            return RateLimited(message, _retry_after(response))
        if status in (401, 402, 403):
            return AuthenticationFailed(message)
        if status in (408, 409) or status >= 500:
            return ProviderUnavailable(message)
        return InvalidRequest(f"{message}: {_error_message(response)}")


def _error_message(response: httpx.Response) -> str:
    try:
        error = response.json()["error"]
        text = error["message"] if isinstance(error, dict) else error
    except (ValueError, KeyError, TypeError):
        text = response.text
    return str(text)[:500]


def _retry_after(response: httpx.Response) -> float | None:
    try:
        return max(0.0, float(response.headers["retry-after"]))
    except (KeyError, ValueError):
        return None


def token_count(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def total(*counts: int | None) -> int | None:
    """Sum of the counts that were reported, or None when none were."""
    known = [c for c in counts if c is not None]
    return sum(known) if known else None
