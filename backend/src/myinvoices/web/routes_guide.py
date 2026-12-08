"""The owner's checklist for closing a month, with the dates of the chosen month."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from myinvoices.domain.period import Period
from myinvoices.domain.tax import due_date
from myinvoices.services.archive import UploadKind
from myinvoices.web.deps import DbSession, Now, Today
from myinvoices.web.render import render
from myinvoices.web.routes_archive import closing_of

router = APIRouter(include_in_schema=False)

OptionalPeriod = Annotated[str, Query(pattern=r"^(\d{4}-(0[1-9]|1[0-2]))?$")]


@router.get("/settings/guide", response_class=HTMLResponse)
def guide(
    request: Request, session: DbSession, now: Now, today: Today, period: OptionalPeriod = ""
) -> HTMLResponse:
    chosen = Period.parse(period) if period else Period.of(today)
    # Early in a month the work is still about the one before: point at it until it is closed.
    unfinished = None
    if not period:
        previous = closing_of(request, session, now, chosen.previous)
        unfinished = previous if previous and not previous.closed else None
    return render(
        request,
        "pages/guide.html",
        active="settings",
        page_title="Zamknięcie miesiąca",
        period=chosen,
        early=due_date(chosen, 20),
        late=due_date(chosen, 25),
        upload_kinds=UploadKind,
        closing=closing_of(request, session, now, chosen),
        unfinished=unfinished,
    )
