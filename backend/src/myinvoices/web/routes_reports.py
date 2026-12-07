"""Monthly and yearly summaries on real data, plus the CSV export."""

from __future__ import annotations

import csv
import io
from decimal import Decimal
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Path, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from myinvoices.domain.money import Money
from myinvoices.domain.period import MONTH_NAMES_PL, Period
from myinvoices.services.annual import AnnualService
from myinvoices.services.errors import ServiceError
from myinvoices.services.reports import MonthFigures, ReportService, Totals, totals_of
from myinvoices.web.charts import bar_chart, donut
from myinvoices.web.deps import DbSession, Now, Today, keep_form
from myinvoices.web.render import render

router = APIRouter(include_in_schema=False, dependencies=[Depends(keep_form)])

REPORT_VIEWS = (("year", "Rok"), ("month", "Miesiąc"))
ViewParam = Annotated[str, Query(pattern="^(year|month)$")]
YearParam = Annotated[int | None, Query(ge=2000, le=2100)]
PeriodParam = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")]
MONTH_SHORT = tuple(name[:3] for name in MONTH_NAMES_PL)


def payout_split(window: list[MonthFigures]) -> tuple[list[Decimal], list[int], list[str]]:
    totals = totals_of(window)
    parts = [
        ("Na rękę", totals.profit, 1),
        ("Ryczałt", totals.income_tax, 2),
        ("ZUS", totals.zus, 3),
        ("VAT-7", totals.vat7, 4),
        ("Koszty", totals.costs_total, 6),
    ]
    return (
        [max(value.amount, Decimal(0)) for _, value, _ in parts],
        [tone for _, _, tone in parts],
        [label for label, _, _ in parts],
    )


def _change(now: Money, before: Money | None) -> Decimal | None:
    """Percent change against the previous year (None without a comparable value)."""
    if before is None or before.amount == 0:
        return None
    return (now - before).amount / before.amount * 100


def _context(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    view: str,
    year: int | None,
    raw_period: str | None,
) -> dict[str, Any]:
    service = ReportService(session, lambda: now)
    year = year or today.year
    report = service.year(year)
    selected = Period.parse(raw_period) if raw_period else Period.of(today)
    if raw_period is None and year != today.year:
        selected = Period(year, 12)
    if selected.year != year:
        selected = Period(year, selected.month)
    selected_figures = report.months[selected.month - 1]
    window = report.months if view == "year" else [selected_figures]
    values, tones, labels = payout_split(window)
    contractors = report.contractors if view == "year" else service.contractors([selected])
    totals: Totals = report.totals if view == "year" else totals_of(window)
    return {
        "view": view,
        "views": REPORT_VIEWS,
        "year": year,
        "selected": selected,
        "selected_key": f"{selected.year:04d}-{selected.month:02d}",
        "previous_key": f"{selected.previous.year:04d}-{selected.previous.month:02d}",
        "next_key": f"{selected.next.year:04d}-{selected.next.month:02d}",
        "months": window,
        "report": report,
        "threshold": service.threshold(report, today) if view == "year" else None,
        "totals": totals,
        "previous": report.previous if view == "year" else None,
        "revenue_change": _change(
            totals.revenue, report.previous.revenue if report.previous and view == "year" else None
        ),
        "profit_change": _change(
            totals.profit, report.previous.profit if report.previous and view == "year" else None
        ),
        "contractors": contractors,
        "bars": bar_chart([m.revenue.amount for m in report.months], width=480, height=240),
        "bar_labels": list(MONTH_SHORT),
        "current_bar": (selected.month - 1) if view == "month" else None,
        "donut_geo": donut(values, tones=tones),
        "donut_labels": labels,
        "estimated": any(m.estimated and m.has_data for m in window),
        "month_labels": MONTH_NAMES_PL,
        "segment_param": f"year={year}&period={selected.year:04d}-{selected.month:02d}&view",
    }


@router.get("/reports", response_class=HTMLResponse)
def reports(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    view: ViewParam = "year",
    year: YearParam = None,
    period: PeriodParam = None,
) -> HTMLResponse:
    context = _context(request, session, now, today, view, year, period)
    return render(request, "pages/reports.html", active="reports", page_title="Raporty", **context)


@router.get("/partials/reports", response_class=HTMLResponse)
def reports_partial(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    view: ViewParam = "year",
    year: YearParam = None,
    period: PeriodParam = None,
) -> HTMLResponse:
    context = _context(request, session, now, today, view, year, period)
    return render(request, "partials/reports_content.html", **context)


def _plain(money: Money) -> str:
    return format(money.amount, "f").replace(".", ",")


@router.get("/reports/export.csv")
def export_csv(
    request: Request, session: DbSession, now: Now, today: Today, year: YearParam = None
) -> Response:
    """The yearly summary as CSV (semicolon-separated, UTF-8 with BOM, opens in Excel)."""
    chosen = year or today.year
    report = ReportService(session, lambda: now).year(chosen)
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(
        [
            "Miesiąc",
            "Przychód netto",
            "Koszty netto",
            "Koszty rzeczywiste",
            "Ryczałt",
            "ZUS",
            "VAT-7",
            "Na rękę",
            "Stan",
        ]
    )
    for m in report.months:
        writer.writerow(
            [
                f"{m.period.year}-{m.period.month:02d}",
                _plain(m.revenue),
                _plain(m.costs_net),
                _plain(m.costs_total),
                _plain(m.income_tax),
                _plain(m.zus),
                _plain(m.vat7),
                _plain(m.profit),
                "szacunek" if m.estimated and m.has_data else m.status.value,
            ]
        )
    t = report.totals
    writer.writerow(
        [
            "Razem",
            _plain(t.revenue),
            _plain(t.costs_net),
            _plain(t.costs_total),
            _plain(t.income_tax),
            _plain(t.zus),
            _plain(t.vat7),
            _plain(t.profit),
            "",
        ]
    )
    return Response(
        content="﻿" + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="raport-{chosen}.csv"'},
    )


YearPath = Annotated[int, Path(ge=2000, le=2100)]


def _annual_page(
    request: Request,
    session: DbSession,
    now: Now,
    year: int,
    errors: list[str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    view = AnnualService(session, lambda: now).year(year)
    return render(
        request,
        "pages/annual.html",
        status_code=status_code,
        active="reports",
        page_title=f"Rozliczenie roczne {year}",
        year=year,
        view=view,
        s=view.settlement,
        errors=errors or [],
    )


@router.get("/reports/annual/{year}", response_class=HTMLResponse)
def annual(request: Request, session: DbSession, now: Now, year: YearPath) -> HTMLResponse:
    return _annual_page(request, session, now, year)


@router.post("/reports/annual/{year}", response_model=None)
def save_annual(
    request: Request,
    session: DbSession,
    now: Now,
    year: YearPath,
    social: Annotated[str, Form()],
    health: Annotated[str, Form()],
) -> HTMLResponse | RedirectResponse:
    try:
        AnnualService(session, lambda: now).save_paid(year, social, health)
    except ServiceError as error:
        session.rollback()
        return _annual_page(request, session, now, year, [str(error)], 400)
    return RedirectResponse(f"/reports/annual/{year}?flash=settings_saved", status_code=303)


@router.get("/reports/annual/{year}/ledger.csv")
def revenue_ledger(session: DbSession, now: Now, year: YearPath) -> Response:
    """The revenue ledger of the year (semicolon-separated, UTF-8 with BOM)."""
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", lineterminator="\r\n")
    writer.writerow(
        ["Lp.", "Data przychodu", "Numer dowodu", "Numer KSeF", "Kontrahent", "Stawka", "Kwota"]
    )
    for index, entry in enumerate(AnnualService(session, lambda: now).ledger(year), start=1):
        name = entry.contractor
        if name.startswith(("=", "+", "-", "@")):
            name = "'" + name  # never let a spreadsheet run a name as a formula
        writer.writerow(
            [
                index,
                entry.day.isoformat(),
                entry.number,
                entry.ksef_number,
                name,
                f"{entry.rate.normalize():f}%",
                _plain(entry.amount),
            ]
        )
    return Response(
        content=chr(0xFEFF) + out.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="ewidencja-przychodow-{year}.csv"'},
    )
