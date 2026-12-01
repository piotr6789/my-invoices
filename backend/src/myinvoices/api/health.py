"""Operational endpoints: liveness, readiness and Prometheus metrics."""

import tempfile

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text

from myinvoices.config import Settings
from myinvoices.observability.metrics import Metrics

router = APIRouter(tags=["ops"])

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def _data_dir_writable(settings: Settings) -> bool:
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=settings.data_dir):
            pass
    except OSError:
        return False
    return True


def _database_usable(request: Request) -> bool:
    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        return False
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        return False
    return True


@router.get("/health")
async def health(request: Request) -> dict[str, str]:
    """Liveness: the process is up. Never touches dependencies."""
    return {"status": "ok", "version": request.app.state.settings.version}


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    """Readiness: the data directory is writable and the database answers."""
    checks = {
        "data_dir": _data_dir_writable(request.app.state.settings),
        "database": _database_usable(request),
    }
    ok = all(checks.values())
    return JSONResponse(
        {"status": "ready" if ok else "not_ready", "checks": checks},
        status_code=200 if ok else 503,
    )


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    metrics_registry: Metrics = request.app.state.metrics
    return Response(metrics_registry.render(), media_type=PROMETHEUS_CONTENT_TYPE)
