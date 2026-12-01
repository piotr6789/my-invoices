"""Application factory. Run with ``uvicorn --factory myinvoices.main:create_app``."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI
from starlette.middleware.gzip import GZipMiddleware

from myinvoices.api import health
from myinvoices.config import Settings, get_settings
from myinvoices.observability.logging import configure_logging
from myinvoices.observability.metrics import Metrics
from myinvoices.observability.middleware import ObservabilityMiddleware


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    metrics = Metrics(version=settings.version)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level, json_logs=settings.log_json)
        structlog.get_logger("myinvoices").info(
            "startup",
            env=settings.env,
            version=settings.version,
            demo_mode=settings.demo_mode,
            ksef_env=settings.ksef_env,
        )
        yield
        structlog.get_logger("myinvoices").info("shutdown")

    app = FastAPI(title="MyInvoices", version=settings.version, lifespan=lifespan)
    app.state.settings = settings
    app.state.metrics = metrics
    app.add_middleware(GZipMiddleware, minimum_size=500)
    app.add_middleware(ObservabilityMiddleware, metrics=metrics)
    app.include_router(health.router)
    return app
