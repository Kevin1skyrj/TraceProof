"""Application factory. Run with ``uvicorn --factory traceproof_api.main:create_app``."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import redis
from fastapi import APIRouter, FastAPI, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from traceproof_api.config import Settings, get_settings
from traceproof_api.deps import Db
from traceproof_api.dispatch import Dispatcher
from traceproof_api.errors import ApiError, install_error_handlers
from traceproof_api.middleware import API_PREFIX, RequestContextMiddleware
from traceproof_api.ratelimit import RateLimiter
from traceproof_api.routes import accounts, analytics, evaluation, traces, workspaces
from traceproof_database.migrate import normalize_url
from traceproof_observability.logs import configure_logging
from traceproof_observability.telemetry import configure_telemetry, observe_app, observe_engine


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    telemetry = configure_telemetry("traceproof-api")
    engine = create_engine(
        normalize_url(settings.database_url.get_secret_value()),
        pool_size=settings.db_pool_size,
        pool_pre_ping=True,
        hide_parameters=True,  # they hold prompts and answers, and errors are logged
    )
    observe_engine(engine, telemetry)
    cache = (
        redis.Redis.from_url(
            settings.redis_url.get_secret_value(),
            socket_timeout=0.25,
            socket_connect_timeout=0.25,
        )
        if settings.redis_url
        else None
    )

    dispatcher = Dispatcher(settings.redis_url.get_secret_value() if settings.redis_url else None)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        dispatcher.close()
        engine.dispose()
        if cache is not None:
            cache.close()

    app = FastAPI(title="TraceProof API", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    # Rows stay readable after commit, when the response is built from them.
    app.state.session_factory = sessionmaker(engine, expire_on_commit=False)
    app.state.rate_limiter = RateLimiter(cache)
    app.state.dispatcher = dispatcher
    app.add_middleware(RequestContextMiddleware, max_body_bytes=settings.max_body_bytes)
    install_error_handlers(app)
    observe_app(app, telemetry)

    api = APIRouter(prefix=API_PREFIX)
    for router in (
        accounts.auth,
        accounts.workspaces,
        accounts.projects,
        traces.router,
        evaluation.datasets,
        evaluation.prompts,
        evaluation.experiments,
        evaluation.evaluations,
        evaluation.other,
        analytics.router,
        workspaces.workspace,
        workspaces.sessions,
        workspaces.feedback,
    ):
        api.include_router(router)
    app.include_router(api)

    @app.get("/health/live", tags=["Health"])
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", tags=["Health"])
    def ready(db: Db) -> dict[str, str]:
        """Redis is not required: without it, rate limits apply per process."""
        try:
            db.execute(text("SELECT 1"))
        except SQLAlchemyError:
            raise ApiError(503, "not_ready", "The database is unavailable") from None
        return {"status": "ok"}

    @app.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    return app
