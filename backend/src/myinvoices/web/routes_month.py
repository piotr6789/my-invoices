"""The month screen on real data: complete, book, re-book, obligations, deductions and payments."""

from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import HTMLResponse

from myinvoices.domain.month import MonthStatus
from myinvoices.domain.period import Period
from myinvoices.domain.tax import ObligationKind
from myinvoices.services.errors import ServiceError
from myinvoices.services.month import MonthService
from myinvoices.web.deps import DbSession, Now, Today
from myinvoices.web.render import render
from myinvoices.web.routes_archive import closing_of

router = APIRouter(include_in_schema=False)

PeriodQuery = Annotated[str | None, Query(alias="period", pattern=r"^\d{4}-\d{2}$")]
PeriodForm = Annotated[str, Form(pattern=r"^\d{4}-\d{2}$")]

OBLIGATION_TITLES = {
    ObligationKind.ZUS: ("ZUS", "składki"),
    ObligationKind.INCOME_TAX: ("Ryczałt", "zaliczka na podatek dochodowy"),
    ObligationKind.VAT7: ("VAT-7", "deklaracja VAT"),
}
REFERENCE_FIELDS = (
    ("zus", ObligationKind.ZUS, "ZUS"),
    ("income_tax", ObligationKind.INCOME_TAX, "Ryczałt"),
    ("vat7", ObligationKind.VAT7, "VAT-7"),
)
STEPS = ("Wystaw faktury", "Oznacz miesiąc jako kompletny", "Zaksięguj")
STEP_HINTS = ("sprzedaż i koszty", "wszystkie faktury wystawione", "podatki do zapłaty")
_STEP_DONE = {
    MonthStatus.OPEN: 0,
    MonthStatus.COMPLETE: 2,
    MonthStatus.BOOKED: 3,
    MonthStatus.NEEDS_REBOOKING: 3,
}


def _service(request: Request, session: DbSession, now: Now) -> MonthService:
    return MonthService(session, lambda: now)


def _steps(status: MonthStatus) -> list[tuple[str, str, str]]:
    done = _STEP_DONE[status]
    result = []
    for index, (title, hint) in enumerate(zip(STEPS, STEP_HINTS, strict=True)):
        state = "done" if index < done else ("current" if index == done else "idle")
        if status is MonthStatus.NEEDS_REBOOKING and index == 2:
            state = "current"
        result.append((title, hint, state))
    return result


def _context(service: MonthService, period: Period, today_period: Period) -> dict[str, Any]:
    overview = service.overview(period)
    days = {}
    for view in overview.obligations:
        days[view.obligation.kind] = (view.obligation.due_date - service.clock().date()).days
    return {
        "overview": overview,
        "period": period,
        "period_key": f"{period.year:04d}-{period.month:02d}",
        "previous_key": _key(period.previous),
        "next_key": _key(period.next),
        "is_current": period == today_period,
        "steps": _steps(overview.status),
        "titles": OBLIGATION_TITLES,
        "reference_fields": REFERENCE_FIELDS,
        "days_left": days,
        "status": overview.status.value,
    }


def _key(period: Period) -> str:
    return f"{period.year:04d}-{period.month:02d}"


def _resolve(service: MonthService, raw: str | None, today: Period) -> Period:
    if raw:
        return Period.parse(raw)
    known = service.periods()
    return known[0] if known else today


@router.get("/month", response_class=HTMLResponse)
def month_page(
    request: Request, session: DbSession, now: Now, today: Today, raw: PeriodQuery = None
) -> HTMLResponse:
    service = _service(request, session, now)
    today_period = Period.of(today)
    period = _resolve(service, raw, today_period)
    return render(
        request,
        "pages/month.html",
        active="month",
        page_title="Miesiąc",
        closing=closing_of(request, session, now, period),
        **_context(service, period, today_period),
    )


@router.get("/partials/month", response_class=HTMLResponse)
def month_partial(
    request: Request, session: DbSession, now: Now, today: Today, raw: PeriodQuery = None
) -> HTMLResponse:
    service = _service(request, session, now)
    today_period = Period.of(today)
    period = _resolve(service, raw, today_period)
    return render(
        request,
        "partials/month_panel.html",
        closing=closing_of(request, session, now, period),
        **_context(service, period, today_period),
    )


def _respond(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    period: Period,
    message: str,
    *,
    error: bool = False,
    warning: bool = False,
) -> HTMLResponse:
    session.commit()  # the archive's database copy must contain this change
    service = _service(request, session, now)
    response = render(
        request,
        "partials/month_panel.html",
        closing=closing_of(request, session, now, period),
        **_context(service, period, Period.of(today)),
    )
    tone = "error" if error else "warning" if warning else "success"
    payload: dict[str, Any] = {"toast": message, "toastTone": tone}
    response.headers["HX-Trigger"] = json.dumps(payload)
    return response


@router.post("/partials/month/complete", response_class=HTMLResponse)
def complete(
    request: Request, session: DbSession, now: Now, today: Today, period: PeriodForm
) -> HTMLResponse:
    target = Period.parse(period)
    try:
        _service(request, session, now).complete(target)
    except ServiceError as error:
        return _respond(request, session, now, today, target, str(error), error=True)
    return _respond(request, session, now, today, target, "Miesiąc oznaczony jako kompletny")


@router.post("/partials/month/reopen", response_class=HTMLResponse)
def reopen(
    request: Request, session: DbSession, now: Now, today: Today, period: PeriodForm
) -> HTMLResponse:
    target = Period.parse(period)
    try:
        _service(request, session, now).reopen(target)
    except ServiceError as error:
        return _respond(request, session, now, today, target, str(error), error=True)
    return _respond(request, session, now, today, target, "Miesiąc ponownie otwarty")


@router.post("/partials/month/book", response_class=HTMLResponse)
def book(
    request: Request, session: DbSession, now: Now, today: Today, period: PeriodForm
) -> HTMLResponse:
    target = Period.parse(period)
    try:
        result = _service(request, session, now).book(target)
    except ServiceError as error:
        return _respond(request, session, now, today, target, str(error), error=True)
    message = (
        f"Zaksięgowano (rewizja {result.revision.number})"
        if result.created
        else "Nic się nie zmieniło: księgowanie jest aktualne"
    )
    return _respond(request, session, now, today, target, message, warning=not result.created)


@router.post("/partials/month/paid", response_class=HTMLResponse)
def paid(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    period: PeriodForm,
    kind: Annotated[ObligationKind, Form()],
    value: Annotated[bool, Form()] = False,
) -> HTMLResponse:
    target = Period.parse(period)
    try:
        _service(request, session, now).mark_paid(target, kind, value)
    except ServiceError as error:
        return _respond(request, session, now, today, target, str(error), error=True)
    return _respond(
        request,
        session,
        now,
        today,
        target,
        "Oznaczono jako opłacone" if value else "Cofnięto oznaczenie",
    )


@router.post("/partials/month/deduction", response_class=HTMLResponse)
def deduction(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    period: PeriodForm,
    ksef_number: Annotated[str, Form()],
    percent: Annotated[str, Form()] = "",
) -> HTMLResponse:
    target = Period.parse(period)
    try:
        value = _parse_percent(percent)
        _service(request, session, now).set_cost_deduction(ksef_number, value)
    except ServiceError as error:
        return _respond(request, session, now, today, target, str(error), error=True)
    return _respond(request, session, now, today, target, "Procent odliczenia VAT zapisany")


@router.post("/partials/month/reference", response_class=HTMLResponse)
def reference(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    period: PeriodForm,
    zus: Annotated[str, Form()] = "",
    income_tax: Annotated[str, Form()] = "",
    vat7: Annotated[str, Form()] = "",
) -> HTMLResponse:
    target = Period.parse(period)
    service = _service(request, session, now)
    try:
        for kind, raw in (
            (ObligationKind.ZUS, zus),
            (ObligationKind.INCOME_TAX, income_tax),
            (ObligationKind.VAT7, vat7),
        ):
            service.set_reference(target, kind, _parse_amount(raw))
    except ServiceError as error:
        session.rollback()
        return _respond(request, session, now, today, target, str(error), error=True)
    return _respond(request, session, now, today, target, "Kwoty z inFakt zapisane")


def _parse_amount(raw: str) -> Decimal | None:
    text = raw.strip().replace(chr(0xA0), "").replace(" ", "").replace(",", ".")
    if not text:
        return None
    try:
        value = Decimal(text)
    except InvalidOperation as error:
        raise ServiceError("Kwota z inFakt musi być liczbą") from error
    if not value.is_finite():
        raise ServiceError("Kwota z inFakt musi być liczbą")
    return value


def _parse_percent(raw: str) -> Decimal | None:
    text = raw.strip().replace(",", ".").rstrip("%").strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation as error:
        raise ServiceError("Procent odliczenia musi być liczbą") from error


@router.get("/partials/deadlines", response_class=HTMLResponse)
def deadlines(request: Request, session: DbSession, now: Now, today: Today) -> HTMLResponse:
    """The "to pay" strip of the dashboard: unpaid obligations of booked months."""
    service = _service(request, session, now)
    return render(
        request,
        "partials/deadlines.html",
        items=service.deadlines(today),
        titles=OBLIGATION_TITLES,
    )
