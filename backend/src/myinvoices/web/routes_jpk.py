"""JPK files: the owner's data they need and the downloads."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from myinvoices.domain.period import Period
from myinvoices.services.errors import ServiceError
from myinvoices.services.jpk import PROFILE_FIELDS, JpkFile, JpkService
from myinvoices.web.deps import DbSession, Now, Today, keep_form
from myinvoices.web.render import render
from myinvoices.web.routes_archive import archive_of

router = APIRouter(include_in_schema=False, dependencies=[Depends(keep_form)])

PeriodParam = Annotated[str, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]
OptionalPeriod = Annotated[str, Query(pattern=r"^(\d{4}-(0[1-9]|1[0-2]))?$")]
YearParam = Annotated[int, Query(ge=2000, le=2100)]


def _page(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    period: Period | None = None,
    errors: list[str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    service = JpkService(session, lambda: now)
    period = period or Period.of(today).previous
    summary, summary_problem = None, ""
    try:
        summary = service.vat_summary(period)
    except ServiceError as error:
        summary_problem = error.messages[0]
    return render(
        request,
        "pages/jpk.html",
        status_code=status_code,
        active="month",
        page_title="Pliki JPK",
        period=period,
        period_key=f"{period.year}-{period.month:02d}",
        year=period.year,
        summary=summary,
        summary_problem=summary_problem,
        profile=service.profile(),
        fields=PROFILE_FIELDS,
        errors=errors or [],
    )


@router.get("/jpk", response_class=HTMLResponse)
def jpk_page(
    request: Request, session: DbSession, now: Now, today: Today, period: OptionalPeriod = ""
) -> HTMLResponse:
    return _page(request, session, now, today, Period.parse(period) if period else None)


@router.post("/jpk", response_model=None)
async def jpk_save(
    request: Request, session: DbSession, now: Now, today: Today
) -> HTMLResponse | RedirectResponse:
    form = {k: str(v) for k, v in (await request.form()).items()}
    try:
        JpkService(session, lambda: now).save_profile(form)
    except ServiceError as error:
        session.rollback()
        return _page(request, session, now, today, errors=error.messages, status_code=400)
    session.commit()
    return RedirectResponse("/jpk?flash=settings_saved", status_code=303)


def _download(file: JpkFile) -> Response:
    return Response(
        file.content,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{file.name}"'},
    )


@router.get("/jpk/v7m.xml", response_model=None)
def download_v7m(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    period: PeriodParam,
    correction: bool = False,
) -> Response:
    chosen = Period.parse(period)
    try:
        file = JpkService(session, lambda: now).v7m(chosen, correction=correction)
    except ServiceError as error:
        return _page(request, session, now, today, chosen, error.messages, 409)
    archive_of(request).keep_jpk(chosen, file.name, file.content, now)
    return _download(file)


@router.get("/jpk/ewp.xml", response_model=None)
def download_ewp(
    request: Request, session: DbSession, now: Now, today: Today, year: YearParam
) -> Response:
    try:
        return _download(JpkService(session, lambda: now).ewp(year))
    except ServiceError as error:
        return _page(request, session, now, today, errors=error.messages, status_code=409)


@router.get("/jpk/fa.xml", response_model=None)
def download_fa(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    start: PeriodParam,
    end: PeriodParam,
) -> Response:
    try:
        service = JpkService(session, lambda: now)
        return _download(service.fa(Period.parse(start), Period.parse(end)))
    except ServiceError as error:
        return _page(request, session, now, today, errors=error.messages, status_code=409)
