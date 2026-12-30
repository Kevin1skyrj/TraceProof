"""The public SDK: ``TraceProof``, its decorators and its spans."""

from __future__ import annotations

import atexit
import functools
import inspect
import logging
import random
import secrets
import threading
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar, Token
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Any, Literal, ParamSpec, Self, TypeVar, cast

import httpx

from traceproof._exporter import BatchExporter, ExportStats, monotonic_ms
from traceproof._serialize import Redactor, capture, redact_sensitive_keys

logger = logging.getLogger("traceproof")
P = ParamSpec("P")
R = TypeVar("R")
SpanKind = Literal["chain", "llm", "retrieval", "embedding", "rerank", "tool", "other"]


class _TraceBuffer:
    """Collects the finished spans of one trace until its root ends."""

    def __init__(self, sampled: bool, fields: dict[str, Any]) -> None:
        self.id = secrets.token_hex(16)
        self.sampled = sampled
        self.fields = fields
        self.spans: list[dict[str, Any]] = []
        self.closed = False
        self.lock = threading.Lock()


class Span:
    """One timed operation. Setters return the span so that calls can be chained."""

    def __init__(
        self, client: TraceProof, buffer: _TraceBuffer, parent: Span | None, name: str, kind: str
    ) -> None:
        self._client = client
        self._buffer = buffer
        self._parent = parent
        self._started = datetime.now(UTC)
        self._clock = monotonic_ms()
        self._ended = False
        self.id = secrets.token_hex(8)
        self._data: dict[str, Any] = {
            "id": self.id,
            "parent_id": parent.id if parent else None,
            "name": name[:200],
            "kind": kind,
            "status": "ok",
            "attributes": {},
        }

    @property
    def trace_id(self) -> str:
        return self._buffer.id

    @property
    def is_recording(self) -> bool:
        return self._buffer.sampled and not self._ended

    def _capture(self, value: Any) -> Any:
        return capture(value, self._client._redactor, self._client._max_chars)

    def _set(self, **values: Any) -> Self:
        if self.is_recording:
            self._data.update({k: v for k, v in values.items() if v is not None})
        return self

    def set_input(self, value: Any) -> Self:
        return self._set(input=self._capture(value)) if self.is_recording else self

    def set_output(self, value: Any) -> Self:
        return self._set(output=self._capture(value)) if self.is_recording else self

    def set_model(
        self,
        model: str,
        *,
        provider: str | None = None,
        parameters: Mapping[str, Any] | None = None,
        prompt_version: str | None = None,
    ) -> Self:
        return self._set(
            model=model,
            provider=provider,
            model_parameters=None if parameters is None else self._capture(parameters),
            prompt_version=prompt_version,
        )

    def set_usage(
        self,
        *,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        estimated_cost_usd: float | None = None,
    ) -> Self:
        """Report usage. Leave a value out when it is unknown; do not pass zero."""
        return self._set(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            estimated_cost_usd=estimated_cost_usd,
        )

    def mark_first_token(self) -> Self:
        if "time_to_first_token_ms" in self._data:
            return self
        return self._set(time_to_first_token_ms=monotonic_ms() - self._clock)

    def set_attributes(self, **attributes: Any) -> Self:
        if self.is_recording:
            self._data["attributes"].update(self._capture(attributes))
        return self

    def record_error(self, error: BaseException) -> Self:
        if not self.is_recording:
            return self
        return self._set(
            status="error",
            error_type=type(error).__name__,
            error_message=self._capture(_message(error)),
        )

    def _end(self) -> None:
        if self._ended:
            return
        latency = max(0.0, monotonic_ms() - self._clock)
        self._ended = True
        buffer = self._buffer
        if not buffer.sampled:
            return
        # Derived from the monotonic clock, so a clock adjustment cannot end a span early.
        self._data["started_at"] = self._started.isoformat()
        self._data["ended_at"] = (self._started + timedelta(milliseconds=latency)).isoformat()
        with buffer.lock:
            if buffer.closed:
                self._client._count_late_span()
                return
            buffer.spans.append(self._data)
            buffer.closed = self._parent is None
        if self._parent is None:
            self._client._exporter.submit({"id": buffer.id, **buffer.fields, "spans": buffer.spans})


_current: ContextVar[Span | None] = ContextVar("traceproof_current_span", default=None)


def _message(error: BaseException) -> str:
    try:
        return str(error)
    except Exception:
        return "<unprintable error>"


class _SpanScope:
    """Works as a context manager, an async context manager and a decorator."""

    def __init__(
        self,
        client: TraceProof,
        name: str | None,
        kind: SpanKind,
        trace_fields: dict[str, Any],
        input: Any = None,
    ) -> None:
        self._client = client
        self._name = name
        self._kind = kind
        self._trace_fields = trace_fields
        self._input = input
        self._active: tuple[Span, Token[Span | None]] | None = None

    def __enter__(self) -> Span:
        if self._active is not None:
            raise RuntimeError("Create a new span for each `with` block")
        span = self._client._start(self._name or "span", self._kind, self._trace_fields)
        if self._input is not None:
            span.set_input(self._input)
        self._active = (span, _current.set(span))
        return span

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._active is None:
            return
        span, token = self._active
        self._active = None
        _current.reset(token)
        try:
            if exc is not None:
                span.record_error(exc)
            span._end()
        except Exception:
            logger.warning("Could not record span %r", self._name, exc_info=True)

    async def __aenter__(self) -> Span:
        return self.__enter__()

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.__exit__(exc_type, exc, tb)

    def __call__(self, func: Callable[P, R]) -> Callable[P, R]:
        if inspect.isgeneratorfunction(func) or inspect.isasyncgenfunction(func):
            raise TypeError(
                f"{func.__qualname__} is a generator, which would be recorded before it runs. "
                "Open `with client.span(...)` around the loop that consumes it instead."
            )
        signature = inspect.signature(func)
        name = self._name or func.__qualname__

        def scope() -> _SpanScope:
            return _SpanScope(self._client, name, self._kind, self._trace_fields)

        def arguments(args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any] | None:
            try:
                bound = signature.bind(*args, **kwargs).arguments
            except TypeError:
                return None  # the call itself is about to raise the real error
            return {k: v for k, v in bound.items() if k not in ("self", "cls")}

        if inspect.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: P.args, **kwargs: P.kwargs) -> Any:
                with scope() as span:
                    if span.is_recording:
                        span.set_input(arguments(args, kwargs))
                    result = await func(*args, **kwargs)
                    if "output" not in span._data:
                        span.set_output(result)
                    return result

            return cast(Callable[P, R], async_wrapper)

        @functools.wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            with scope() as span:
                if span.is_recording:
                    span.set_input(arguments(args, kwargs))
                result = func(*args, **kwargs)
                if "output" not in span._data:
                    span.set_output(result)
                return result

        return wrapper


class TraceProof:
    """Records traces and sends them in the background.

    ``project`` labels the client in logs. The API key decides which project receives data.
    """

    def __init__(
        self,
        api_key: str,
        project: str,
        *,
        base_url: str = "http://localhost:8000",
        enabled: bool = True,
        sample_rate: float = 1.0,
        redactor: Redactor | None = redact_sensitive_keys,
        max_chars: int = 32_000,
        batch_size: int = 50,
        max_queue_size: int = 2_000,
        flush_interval: float = 1.0,
        timeout: float = 5.0,
        max_retries: int = 4,
        backoff_base: float = 0.5,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not 0.0 <= sample_rate <= 1.0:
            raise ValueError("sample_rate must be between 0 and 1")
        if batch_size < 1 or max_queue_size < 1:
            raise ValueError("batch_size and max_queue_size must be positive")
        if flush_interval <= 0 or timeout <= 0:
            raise ValueError("flush_interval and timeout must be positive")
        self.project = project
        self._sample_rate = sample_rate if enabled else 0.0
        self._redactor = redactor
        self._max_chars = max_chars
        self._late_spans = 0
        self._http = httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=timeout,
            transport=transport,
        )
        self._exporter = BatchExporter(
            self._http,
            batch_size=batch_size,
            max_queue_size=max_queue_size,
            flush_interval=flush_interval,
            max_retries=max_retries,
            backoff_base=backoff_base,
        )
        atexit.register(self.shutdown)

    def trace(
        self,
        name: str | None = None,
        *,
        kind: SpanKind = "chain",
        session_id: str | None = None,
        user_id: str | None = None,
        tags: Sequence[str] = (),
        metadata: Mapping[str, Any] | None = None,
    ) -> _SpanScope:
        """Start a trace, or a nested span when a trace is already active."""
        fields: dict[str, Any] = {
            "session_id": session_id,
            "user_id": user_id,
            "tags": list(tags),
            "metadata": capture(dict(metadata or {}), self._redactor, self._max_chars),
        }
        return _SpanScope(self, name, kind, fields)

    def span(self, name: str, *, kind: SpanKind = "other", input: Any = None) -> _SpanScope:
        """Start a nested span. Without an active trace it becomes a trace of its own."""
        return _SpanScope(self, name, kind, {"tags": [], "metadata": {}}, input)

    def current_span(self) -> Span | None:
        return _current.get()

    def bind(self, func: Callable[P, R]) -> Callable[P, R]:
        """Carry the active span into another thread; executors do not do so themselves."""
        parent = _current.get()

        @functools.wraps(func)
        def bound(*args: P.args, **kwargs: P.kwargs) -> R:
            token = _current.set(parent)
            try:
                return func(*args, **kwargs)
            finally:
                _current.reset(token)

        return bound

    @property
    def stats(self) -> ExportStats:
        return self._exporter.stats

    @property
    def late_spans(self) -> int:
        """Spans lost because they ended after the root of their trace."""
        return self._late_spans

    def flush(self, timeout: float = 10.0) -> bool:
        return self._exporter.flush(timeout)

    def shutdown(self, timeout: float = 5.0) -> bool:
        atexit.unregister(self.shutdown)
        finished = self._exporter.shutdown(timeout)
        if finished:
            self._http.close()
        return finished

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.shutdown()

    def _start(self, name: str, kind: str, trace_fields: dict[str, Any]) -> Span:
        parent = _current.get()
        if parent is not None and parent._client is self:
            return Span(self, parent._buffer, parent, name, kind)
        sampled = random.random() < self._sample_rate  # noqa: S311
        return Span(self, _TraceBuffer(sampled, trace_fields), None, name, kind)

    def _count_late_span(self) -> None:
        self._late_spans += 1
