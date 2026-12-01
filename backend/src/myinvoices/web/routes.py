"""HTML pages and htmx partials. Thin: they pick a template and pass presentation data.

Phase 1 serves synthetic prototype data (``prototype_data``); the routes keep their shape when the
real services replace it.
"""

import asyncio
import json
from decimal import Decimal
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from myinvoices.web import prototype_data as proto
from myinvoices.web.charts import area_chart, area_series, bar_chart, donut
from myinvoices.web.design_gallery import (
    BARS,
    DONUT_LABELS,
    DONUT_TONES,
    DONUT_VALUES,
    MONTHS,
    PERIODS,
    SAMPLE_INVOICES,
    color_token_names,
    sample_value_series,
)

router = APIRouter(include_in_schema=False)

PeriodQuery = Annotated[str, Query(pattern="^(3M|6M|12M)$")]
InvoiceFilter = Annotated[str, Query(pattern="^(all|draft|sent|paid)$")]
CostFilter = Annotated[str, Query(pattern="^(all|open)$")]
MonthState = Annotated[str, Query(pattern="^(open|complete|booked|stale)$")]
ReportView = Annotated[str, Query(pattern="^(year|month)$")]


def _render(request: Request, template: str, **context: object) -> HTMLResponse:
    response: HTMLResponse = request.app.state.templates.TemplateResponse(
        request, template, context
    )
    return response


async def _latency(request: Request) -> None:
    """Prototype only: simulated server latency so the loaders can be judged."""
    await asyncio.sleep(request.app.state.settings.demo_latency_ms / 1000)


def _split_geometry(split: list[proto.SplitPart]) -> tuple[object, list[str]]:
    values = [max(part.value.amount, Decimal(0)) for part in split]
    tones = [part.tone for part in split]
    return donut(values, tones=tones), [part.label for part in split]


# ---- Dashboard ---------------------------------------------------------------------------------


def _dashboard_context(period: str) -> dict[str, object]:
    view = proto.build_dashboard(period)
    geo, labels = _split_geometry(view.split)
    return {
        "view": view,
        "periods": proto.DASHBOARD_PERIODS,
        "donut_geo": geo,
        "donut_labels": labels,
        "bars": bar_chart(view.revenue_series, width=480, height=240),
        "bar_labels": view.month_labels,
    }


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, period: PeriodQuery = proto.DEFAULT_PERIOD) -> HTMLResponse:
    return _render(
        request,
        "pages/dashboard.html",
        active="dashboard",
        page_title="Pulpit",
        **_dashboard_context(period),
    )


@router.get("/partials/dashboard", response_class=HTMLResponse)
async def dashboard_partial(
    request: Request, period: PeriodQuery = proto.DEFAULT_PERIOD
) -> HTMLResponse:
    await _latency(request)
    return _render(request, "partials/dashboard_content.html", **_dashboard_context(period))


# ---- Invoices ----------------------------------------------------------------------------------


@router.get("/invoices", response_class=HTMLResponse)
async def invoices(request: Request, status: InvoiceFilter = "all") -> HTMLResponse:
    return _render(
        request,
        "pages/invoices.html",
        active="invoices",
        page_title="Faktury",
        filters=proto.INVOICE_FILTERS,
        selected=status,
        items=proto.filter_invoices(status),
    )


@router.get("/partials/invoices", response_class=HTMLResponse)
async def invoices_partial(request: Request, status: InvoiceFilter = "all") -> HTMLResponse:
    await _latency(request)
    return _render(request, "partials/invoices_table.html", items=proto.filter_invoices(status))


async def _lines_from_form(request: Request) -> list[proto.LineInput]:
    form = await request.form()
    lines: list[proto.LineInput] = []
    index = 0
    while f"name_{index}" in form:
        lines.append(
            proto.LineInput(
                str(form.get(f"name_{index}", "")),
                proto.parse_decimal(str(form.get(f"qty_{index}", "0"))),
                proto.parse_decimal(str(form.get(f"price_{index}", "0"))),
                str(form.get(f"vat_{index}", "23%")),
            )
        )
        index += 1
    return lines


@router.get("/invoices/new", response_class=HTMLResponse)
async def invoice_new(request: Request) -> HTMLResponse:
    lines = list(proto.DEFAULT_LINES)
    return _render(
        request,
        "pages/invoice_new.html",
        active="invoices",
        page_title="Nowa faktura",
        buyers=proto.BUYERS,
        lines=lines,
        vat_options=list(proto.VAT_OPTIONS),
        totals=proto.calculate_totals(lines),
        today=proto.TODAY,
    )


@router.post("/partials/invoice-totals", response_class=HTMLResponse)
async def invoice_totals(request: Request) -> HTMLResponse:
    totals = proto.calculate_totals(await _lines_from_form(request))
    return _render(request, "partials/invoice_totals.html", totals=totals)


@router.get("/partials/invoice-line", response_class=HTMLResponse)
async def invoice_line(request: Request, n: Annotated[int, Query(ge=0, le=50)]) -> HTMLResponse:
    return _render(
        request,
        "partials/invoice_line.html",
        n=n,
        line=proto.LineInput("", proto.parse_decimal("1"), proto.parse_decimal("0"), "23%"),
        vat_options=list(proto.VAT_OPTIONS),
    )


# ---- Costs (fetched from KSeF) -----------------------------------------------------------------


@router.get("/costs", response_class=HTMLResponse)
async def costs(
    request: Request, kind: Annotated[str, Query(alias="filter", pattern="^(all|open)$")] = "all"
) -> HTMLResponse:
    late = request.app.state.late_cost_fetched
    return _render(
        request,
        "pages/costs.html",
        active="costs",
        page_title="Koszty",
        filters=proto.COST_FILTERS,
        selected=kind,
        items=proto.filter_costs(kind, with_late=late),
    )


@router.get("/partials/costs", response_class=HTMLResponse)
async def costs_partial(
    request: Request, kind: Annotated[str, Query(alias="filter", pattern="^(all|open)$")] = "all"
) -> HTMLResponse:
    await _latency(request)
    late = request.app.state.late_cost_fetched
    return _render(
        request, "partials/costs_table.html", items=proto.filter_costs(kind, with_late=late)
    )


@router.post("/partials/costs/fetch", response_class=HTMLResponse)
async def costs_fetch(request: Request) -> HTMLResponse:
    """Prototype of "Fetch from KSeF": the first call brings one new invoice, later ones none."""
    await _latency(request)
    new = not request.app.state.late_cost_fetched
    request.app.state.late_cost_fetched = True
    response = _render(
        request,
        "partials/costs_table.html",
        items=proto.filter_costs("all", with_late=True),
        highlight_new=new,
    )
    message = "Pobrano 1 nową fakturę z KSeF" if new else "Brak nowych faktur w KSeF"
    response.headers["HX-Trigger"] = json.dumps({"toast": message})
    return response


# ---- Month: closing, booking, obligations ------------------------------------------------------


@router.get("/month", response_class=HTMLResponse)
async def month(request: Request, state: MonthState = proto.DEFAULT_MONTH_STATE) -> HTMLResponse:
    return _render(
        request,
        "pages/month.html",
        active="month",
        page_title="Miesiąc",
        view=proto.build_month(state),
    )


@router.get("/partials/month", response_class=HTMLResponse)
async def month_partial(
    request: Request, state: MonthState = proto.DEFAULT_MONTH_STATE
) -> HTMLResponse:
    await _latency(request)
    return _render(request, "partials/month_panel.html", view=proto.build_month(state))


# ---- Reports -----------------------------------------------------------------------------------


def _report_context(view: str) -> dict[str, object]:
    report = proto.build_report(view)
    geo, labels = _split_geometry(report.split)
    return {
        "report": report,
        "views": proto.REPORT_VIEWS,
        "donut_geo": geo,
        "donut_labels": labels,
        "bars": bar_chart(report.revenue_series, width=480, height=240),
        "bar_labels": report.month_labels,
    }


@router.get("/reports", response_class=HTMLResponse)
async def reports(request: Request, view: ReportView = "year") -> HTMLResponse:
    return _render(
        request,
        "pages/reports.html",
        active="reports",
        page_title="Raporty",
        **_report_context(view),
    )


@router.get("/partials/reports", response_class=HTMLResponse)
async def reports_partial(request: Request, view: ReportView = "year") -> HTMLResponse:
    await _latency(request)
    return _render(request, "partials/reports_content.html", **_report_context(view))


# ---- Settings and design gallery ---------------------------------------------------------------


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request) -> HTMLResponse:
    return _render(request, "pages/settings.html", active="settings", page_title="Ustawienia")


@router.get("/design", response_class=HTMLResponse)
async def design_gallery(request: Request) -> HTMLResponse:
    settings = request.app.state.settings
    labels, values, texts = sample_value_series()
    area = area_chart(values)
    return _render(
        request,
        "pages/design.html",
        active="design",
        page_title="Biblioteka komponentów",
        tokens=color_token_names(settings.static_dir / "css" / "tokens.css"),
        periods=PERIODS,
        invoices=SAMPLE_INVOICES,
        donut_geo=donut(DONUT_VALUES, tones=DONUT_TONES),
        donut_labels=DONUT_LABELS,
        area_geo=area,
        area_series=area_series(area, labels, texts),
        bars=bar_chart(BARS),
        months=MONTHS,
    )
