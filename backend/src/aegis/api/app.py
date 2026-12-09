"""FastAPI application factory."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from aegis import __version__
from aegis.api.errors import install_error_handlers
from aegis.api.middleware import CorrelationMiddleware
from aegis.api.routers import ROUTERS
from aegis.core.config import get_settings
from aegis.core.logging import configure_logging, get_logger
from aegis.core.otel import setup_tracing
from aegis.db.session import dispose_engine
from aegis.events.bus import close_redis

log = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    s = get_settings()
    log.info(
        "api.start", version=__version__, env=s.env.value, mode=s.data_mode.value, llm=s.llm_provider.value
    )
    yield
    await close_redis()
    await dispose_engine()


def create_app() -> FastAPI:
    s = get_settings()
    configure_logging(s.log_level, s.log_json)
    app = FastAPI(
        title="AEGIS API",
        version=__version__,
        summary="Autonomous AI incident intelligence and response. Proof, not prose.",
        lifespan=lifespan,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.add_middleware(CorrelationMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Correlation-ID", "Last-Event-ID"],
        expose_headers=["X-Correlation-ID"],
    )
    install_error_handlers(app)
    for r in ROUTERS:
        app.include_router(r)
    setup_tracing(app, s.service_name)
    return app
