"""Operational endpoints: liveness, readiness and Prometheus metrics."""

import tempfile

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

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


@router.get("/health")
async def health(request: Request) -> dict[str, str]:
    """Liveness: the process is up. Never touches dependencies."""
    return {"status": "ok", "version": request.app.state.settings.version}


@router.get("/ready")
async def ready(request: Request) -> JSONResponse:
    """Readiness: dependencies needed to serve traffic are usable (DB check arrives with the DB)."""
    checks = {"data_dir": _data_dir_writable(request.app.state.settings)}
    ok = all(checks.values())
    return JSONResponse(
        {"status": "ready" if ok else "not_ready", "checks": checks},
        status_code=200 if ok else 503,
    )


@router.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> Response:
    metrics_registry: Metrics = request.app.state.metrics
    return Response(metrics_registry.render(), media_type=PROMETHEUS_CONTENT_TYPE)
