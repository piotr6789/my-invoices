"""The document archive of a month: what is in it, imports, downloads."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response

from myinvoices.domain.period import Period
from myinvoices.services.archive import (
    FOLDERS,
    MAX_UPLOAD_BYTES,
    Archive,
    ArchiveService,
    UploadKind,
)
from myinvoices.services.closing import Closing, ClosingService
from myinvoices.services.errors import ServiceError
from myinvoices.services.month import MonthService
from myinvoices.web.deps import DbSession, Now, Today
from myinvoices.web.render import render

router = APIRouter(include_in_schema=False)

PERIOD_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
PeriodParam = Annotated[str, Query(pattern=PERIOD_PATTERN)]
OptionalPeriod = Annotated[str, Query(pattern=r"^(\d{4}-(0[1-9]|1[0-2]))?$")]
PeriodForm = Annotated[str, Form(pattern=PERIOD_PATTERN)]


def archive_of(request: Request) -> Archive:
    return Archive(request.app.state.settings.archive_dir)


def archive_service(request: Request, session: DbSession, now: Now) -> ArchiveService:
    settings = request.app.state.settings
    return ArchiveService(
        session,
        archive_of(request),
        settings.db_path,
        lambda: now,
        request.app.state.ksef_client,
        settings.ksef_env,
    )


def closing_of(request: Request, session: DbSession, now: Now, period: Period) -> Closing | None:
    """The checklist of a month settled here that has already started, else None."""
    first = Period.parse(request.app.state.settings.first_month)
    if not first <= period <= Period.of(now.date()):
        return None
    service = ClosingService(
        MonthService(session, lambda: now), archive_service(request, session, now)
    )
    return service.check(period)


def _page(
    request: Request,
    session: DbSession,
    now: Now,
    period: Period,
    errors: list[str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    problems = archive_service(request, session, now).refresh(period)
    files = archive_of(request).files(period)
    return render(
        request,
        "pages/archive.html",
        status_code=status_code,
        active="month",
        page_title="Archiwum",
        period=period,
        period_key=_key(period),
        previous_key=_key(period.previous),
        next_key=_key(period.next),
        folders=[
            (key, label, [f for f in files if f.folder == key]) for key, label in FOLDERS.items()
        ],
        location=f"data/{request.app.state.settings.archive_dir.name}/"
        f"{period.year:04d}/{period.month:02d}",
        kinds=list(UploadKind),
        closing=closing_of(request, session, now, period),
        problems=problems,
        errors=errors or [],
    )


def _key(period: Period) -> str:
    return f"{period.year:04d}-{period.month:02d}"


@router.get("/archive", response_class=HTMLResponse)
def archive_page(
    request: Request, session: DbSession, now: Now, today: Today, period: OptionalPeriod = ""
) -> HTMLResponse:
    return _page(request, session, now, Period.parse(period) if period else Period.of(today))


@router.post("/archive/upload", response_model=None)
async def upload(
    request: Request,
    session: DbSession,
    now: Now,
    period: PeriodForm,
    kind: Annotated[UploadKind, Form()],
    file: Annotated[UploadFile, File()],
    back: Annotated[str, Form(pattern="^(archive|guide)$")] = "archive",
) -> HTMLResponse | RedirectResponse:
    chosen = Period.parse(period)
    content = await file.read(MAX_UPLOAD_BYTES + 1)
    try:
        archive_of(request).add_upload(chosen, kind, file.filename or "", content, now)
    except ServiceError as error:
        return _page(request, session, now, chosen, error.messages, 400)
    page = "/settings/guide" if back == "guide" else "/archive"
    return RedirectResponse(f"{page}?period={period}&flash=file_added", status_code=303)


@router.post("/archive/delete", response_model=None)
def delete(
    request: Request,
    session: DbSession,
    now: Now,
    period: PeriodForm,
    path: Annotated[str, Form()],
) -> HTMLResponse | RedirectResponse:
    chosen = Period.parse(period)
    try:
        archive_of(request).remove_upload(chosen, path)
    except ServiceError as error:
        return _page(request, session, now, chosen, error.messages, 400)
    return RedirectResponse(f"/archive?period={period}&flash=deleted", status_code=303)


@router.get("/archive/file", response_model=None)
def download(request: Request, period: PeriodParam, path: str) -> Response:
    found = archive_of(request).find(Period.parse(period), path)
    if found is None:
        return Response("Nie ma takiego pliku w archiwum", status_code=404)
    return FileResponse(found, filename=found.name, media_type="application/octet-stream")


@router.get("/archive/zip", response_model=None)
def download_zip(request: Request, period: PeriodParam) -> Response:
    return Response(
        archive_of(request).zip(Period.parse(period)),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="archiwum-{period}.zip"'},
    )
