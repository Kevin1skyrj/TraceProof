"""Request ids, access logs, metrics and the body size limit, as plain ASGI."""

from __future__ import annotations

import re
import time
import uuid

import structlog
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from traceproof_api.errors import error_body
from traceproof_observability.metrics import HTTP_LATENCY, HTTP_REQUESTS

log = structlog.get_logger()
API_PREFIX = "/api/v1"
_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}
_SAFE_REQUEST_ID = re.compile(rb"[A-Za-z0-9_-]{1,64}")


def _route_template(scope: Scope) -> str:
    """The matched path template. FastAPI reports it relative to the included router."""
    template: str = getattr(scope.get("route"), "path", "unmatched")
    if template != "unmatched" and scope["path"].startswith(API_PREFIX + "/"):
        return API_PREFIX + template.removeprefix(API_PREFIX)
    return template


class RequestContextMiddleware:
    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self.app = app
        self.max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        supplied = headers.get(b"x-request-id", b"")
        # Checked before use, because this value is written to logs and echoed back.
        valid = _SAFE_REQUEST_ID.fullmatch(supplied)
        request_id = supplied.decode() if valid else uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        too_large = f"Request body exceeds {self.max_body_bytes} bytes"
        started = time.perf_counter()
        status = 500
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > self.max_body_bytes:
                # FastAPI turns any other exception raised while reading a body into a 400.
                raise HTTPException(413, too_large)
            return message

        async def tagged_send(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message["headers"] = [
                    *message.get("headers", []),
                    (b"x-request-id", request_id.encode()),
                ]
            await send(message)

        try:
            length = headers.get(b"content-length", b"0")
            if length.isdigit() and int(length) > self.max_body_bytes:
                body = error_body(request_id, "payload_too_large", too_large, None)
                await JSONResponse(body, 413)(scope, receive, tagged_send)
            else:
                await self.app(scope, limited_receive, tagged_send)
        finally:
            elapsed = time.perf_counter() - started
            route = _route_template(scope)
            # Clients can invent methods, and each new label value would be kept forever.
            method = scope["method"] if scope["method"] in _METHODS else "OTHER"
            HTTP_REQUESTS.labels(method, route, str(status)).inc()
            HTTP_LATENCY.labels(method, route).observe(elapsed)
            log.info(
                "request",
                method=method,
                route=route,
                status=status,
                duration_ms=round(elapsed * 1000, 2),
            )
