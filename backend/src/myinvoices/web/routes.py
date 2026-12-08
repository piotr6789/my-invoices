"""HTML pages and htmx partials. Thin: they pick a template and pass presentation data.

The dashboard reads real data through ``DashboardService``; the design gallery still shows
synthetic sample data.
"""

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from myinvoices.domain.period import Period
from myinvoices.services.dashboard import DEFAULT_PERIOD, DashboardService
from myinvoices.services.dashboard import PERIODS as DASHBOARD_PERIODS
from myinvoices.web.charts import area_chart, area_series, bar_chart, donut
from myinvoices.web.deps import DbSession, Now, Today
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
from myinvoices.web.render import render
from myinvoices.web.routes_reports import MONTH_SHORT, payout_split

router = APIRouter(include_in_schema=False)

PeriodQuery = Annotated[str, Query(pattern="^(3M|6M|12M)$")]
CostFilter = Annotated[str, Query(pattern="^(all|open)$")]


def _render(request: Request, template: str, **context: Any) -> HTMLResponse:
    return render(request, template, sample_data=True, **context)


# ---- Dashboard ---------------------------------------------------------------------------------


def _months_label(span: tuple[Period, Period]) -> str:
    first, last = span
    start = MONTH_SHORT[first.month - 1]
    if first == last:
        return f"{start} {last.year}"
    return f"{start}-{MONTH_SHORT[last.month - 1]} {last.year}"


def _dashboard_context(session: DbSession, now: Now, today: Today, period: str) -> dict[str, Any]:
    view = DashboardService(session, lambda: now).view(period, today)
    values, tones, labels = payout_split(view.months)
    return {
        "view": view,
        "compared": (
            " do ".join(_months_label(span) for span in view.compared) if view.compared else None
        ),
        "periods": DASHBOARD_PERIODS,
        "donut_geo": donut(values, tones=tones),
        "donut_labels": labels,
        "bars": bar_chart([m.revenue.amount for m in view.months], width=480, height=240),
        "bar_labels": [MONTH_SHORT[m.period.month - 1] for m in view.months],
        "current_bar": next(
            (i for i, m in enumerate(view.months) if m.period == Period.of(today)), None
        ),
    }


@router.get("/", response_class=HTMLResponse)
def dashboard(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    period: PeriodQuery = DEFAULT_PERIOD,
) -> HTMLResponse:
    return render(
        request,
        "pages/dashboard.html",
        active="dashboard",
        page_title="Pulpit",
        **_dashboard_context(session, now, today, period),
    )


@router.get("/partials/dashboard", response_class=HTMLResponse)
def dashboard_partial(
    request: Request,
    session: DbSession,
    now: Now,
    today: Today,
    period: PeriodQuery = DEFAULT_PERIOD,
) -> HTMLResponse:
    return render(
        request,
        "partials/dashboard_content.html",
        **_dashboard_context(session, now, today, period),
    )


# ---- Design gallery ----------------------------------------------------------------------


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
