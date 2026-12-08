"""Application factory. Run with ``uvicorn --factory myinvoices.main:create_app``."""

import asyncio
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime

import structlog
from fastapi import FastAPI
from starlette.middleware.gzip import GZipMiddleware

from myinvoices import localtime
from myinvoices.api import health
from myinvoices.config import Settings, get_settings
from myinvoices.db.session import make_engine, make_session_factory, run_migrations, session_scope
from myinvoices.domain.period import Period
from myinvoices.integrations.ksef.factory import (
    KsefEnvironmentNotEnabledError,
    build_ksef_client,
)
from myinvoices.integrations.ksef.fake import FakeKsefClient
from myinvoices.integrations.ksef.xades import CertificateError, KsefCertificate
from myinvoices.observability.logging import configure_logging
from myinvoices.observability.metrics import Metrics
from myinvoices.observability.middleware import ObservabilityMiddleware
from myinvoices.services.archive import Archive, ArchiveService
from myinvoices.services.backup import BackupError, create_backup, is_due
from myinvoices.services.demo import seed_demo, seed_demo_inbox
from myinvoices.services.ksef_sync import SyncCoordinator
from myinvoices.web import routes as web_routes
from myinvoices.web import (
    routes_archive,
    routes_contractors,
    routes_costs,
    routes_exports,
    routes_guide,
    routes_invoices,
    routes_jpk,
    routes_month,
    routes_reports,
    routes_tax,
)
from myinvoices.web.security import SecurityHeadersMiddleware
from myinvoices.web.static_files import VersionedStaticFiles
from myinvoices.web.templating import build_templates

BACKUP_CHECK_SECONDS = 3600


async def run_scheduled_backups(settings: Settings, clock: Callable[[], datetime]) -> None:
    """Take a verified backup when the newest one is over a day old; check again every hour."""
    logger = structlog.get_logger("myinvoices.backup")
    backup_dir = settings.data_dir / "backups"
    while True:
        now = clock()
        try:
            if is_due(backup_dir, now):
                info = await asyncio.to_thread(create_backup, settings.db_path, backup_dir, now)
                logger.info("backup_created", file=info.path.name, size_bytes=info.size_bytes)
        except BackupError:
            logger.exception("backup_failed")
        await asyncio.sleep(BACKUP_CHECK_SECONDS)


def refresh_archive(app: FastAPI) -> None:
    """Keep the folders of the running and the previous month filled without being asked."""
    settings: Settings = app.state.settings
    current = Period.of(app.state.clock().date())
    first = Period.parse(settings.first_month)
    with session_scope(app.state.session_factory) as session:
        service = ArchiveService(
            session,
            Archive(settings.archive_dir),
            settings.db_path,
            app.state.clock,
            app.state.ksef_client,
            settings.ksef_env,
        )
        for period in (current.previous, current):
            if period >= first:
                service.refresh(period)


async def run_scheduled_archive(app: FastAPI) -> None:
    while True:
        try:
            await asyncio.to_thread(refresh_archive, app)
        except Exception:  # a locked file or a KSeF hiccup must not stop the schedule
            structlog.get_logger("myinvoices.archive").exception("archive_refresh_failed")
        await asyncio.sleep(BACKUP_CHECK_SECONDS)


def _load_ksef_certificate(settings: Settings) -> KsefCertificate | None:
    """The configured KSeF certificate, or None (a broken one is logged, never fatal)."""
    if not settings.ksef_cert_file or not settings.ksef_key_file:
        return None
    password = settings.ksef_key_password
    try:
        return KsefCertificate.load(
            settings.data_dir / settings.ksef_cert_file,
            settings.data_dir / settings.ksef_key_file,
            password.get_secret_value() if password else None,
        )
    except (CertificateError, ValueError) as error:
        structlog.get_logger("myinvoices").warning("ksef_certificate_unusable", reason=str(error))
        return None


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    metrics = Metrics(version=settings.version)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level, json_logs=settings.log_json)
        logger = structlog.get_logger("myinvoices")
        try:
            engine = make_engine(settings.db_path)
            run_migrations(engine)
            app.state.engine = engine
            app.state.session_factory = make_session_factory(engine)
            if settings.demo_active:
                with session_scope(app.state.session_factory) as session:
                    seeded = seed_demo(session, app.state.clock)
                logger.info("demo_data", seeded=seeded)
            elif settings.demo_mode:
                logger.error("demo_mode_ignored_in_prod")
        except Exception:  # the app still starts; /ready reports the database as unusable
            logger.exception("database_unavailable", path=str(settings.db_path))
            app.state.engine = None
            app.state.session_factory = None
        structlog.get_logger("myinvoices").info(
            "startup",
            env=settings.env,
            version=settings.version,
            demo_mode=settings.demo_active,
            ksef_env=settings.ksef_env,
        )
        startup_sync: asyncio.Task[object] | None = None
        client = app.state.ksef_client
        if app.state.session_factory is not None and client is not None:
            app.state.sync = SyncCoordinator(app.state.session_factory, client, app.state.clock)
            if settings.demo_active and isinstance(client, FakeKsefClient):
                seed_demo_inbox(client)
            if settings.ksef_sync_on_start:
                startup_sync = asyncio.create_task(asyncio.to_thread(app.state.sync.run, "start"))
        schedules: list[asyncio.Task[None]] = []
        if app.state.session_factory is not None and not settings.demo_active:
            schedules = [
                asyncio.create_task(run_scheduled_backups(settings, app.state.clock)),
                asyncio.create_task(run_scheduled_archive(app)),
            ]
        yield
        for task in schedules:
            task.cancel()
        await asyncio.gather(*schedules, return_exceptions=True)
        if startup_sync is not None:
            await asyncio.gather(startup_sync, return_exceptions=True)
        if app.state.engine is not None:
            app.state.engine.dispose()
        logger.info("shutdown")

    app = FastAPI(title="MyInvoices", version=settings.version, lifespan=lifespan)
    app.state.settings = settings
    app.state.metrics = metrics
    metrics.bind_domain(lambda: getattr(app.state, "session_factory", None))
    app.state.templates = build_templates(
        settings.version, settings.ksef_env, demo_mode=settings.demo_active
    )
    app.state.clock = localtime.now
    app.state.sync = None
    try:
        app.state.ksef_client = build_ksef_client(
            settings.ksef_env,
            app.state.clock,
            token=settings.ksef_token.get_secret_value() if settings.ksef_token else None,
            nip=settings.ksef_nip,
            certificate=_load_ksef_certificate(settings),
            allow_send=settings.ksef_allow_send and not settings.demo_active,
            app_env=settings.env,
        )
    except KsefEnvironmentNotEnabledError:
        app.state.ksef_client = None  # features needing KSeF are disabled and say so
    app.state.templates.env.globals["ksef_sends"] = app.state.ksef_client is not None and (
        settings.ksef_env == "fake" or settings.ksef_allow_send
    )
    app.add_middleware(GZipMiddleware, minimum_size=500)
    app.add_middleware(ObservabilityMiddleware, metrics=metrics)
    app.add_middleware(SecurityHeadersMiddleware)
    app.include_router(health.router)
    app.include_router(routes_invoices.router)
    app.include_router(routes_contractors.router)
    app.include_router(routes_costs.router)
    app.include_router(routes_month.router)
    app.include_router(routes_archive.router)
    app.include_router(routes_tax.router)
    app.include_router(routes_jpk.router)
    app.include_router(routes_guide.router)
    app.include_router(routes_reports.router)
    app.include_router(routes_exports.router)
    app.include_router(web_routes.router)
    app.mount("/static", VersionedStaticFiles(directory=settings.static_dir), name="static")
    return app
