"""Cost invoices received from KSeF: the list, the Fetch button and the sync status chip."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from fastapi.responses import HTMLResponse

from myinvoices.db.repositories import CostRepository, SyncRepository
from myinvoices.services.ksef_sync import SyncCoordinator, SyncResult
from myinvoices.web.deps import DbSession
from myinvoices.web.render import render

router = APIRouter(include_in_schema=False)

STALE_AFTER_DAYS = 3  # the same limit as the Grafana alert on the last successful sync
COST_FILTERS = (("all", "Wszystkie"), ("open", "Nieuwzględnione"))
FilterParam = Annotated[str, Query(alias="filter", pattern="^(all|open)$")]


def _sync_context(request: Request, session: DbSession) -> dict[str, Any]:
    coordinator: SyncCoordinator | None = request.app.state.sync
    repository = SyncRepository(session)
    last = repository.last_run()
    success = repository.state().last_success_at
    now = request.app.state.clock()
    stale_days = (now - success).days if success is not None else None
    return {
        "sync_stale_days": stale_days
        if stale_days is not None and stale_days >= STALE_AFTER_DAYS
        else None,
        "sync_available": coordinator is not None,
        "sync_running": bool(coordinator and coordinator.running),
        "last_run": last,
        "ksef_env": request.app.state.settings.ksef_env,
    }


def _table_context(session: DbSession, kind: str) -> dict[str, Any]:
    return {"items": CostRepository(session).all(only_open=kind == "open")}


@router.get("/costs", response_class=HTMLResponse)
def costs_page(request: Request, session: DbSession, kind: FilterParam = "all") -> HTMLResponse:
    return render(
        request,
        "pages/costs.html",
        active="costs",
        page_title="Koszty",
        filters=COST_FILTERS,
        selected=kind,
        **_table_context(session, kind),
        **_sync_context(request, session),
    )


@router.get("/partials/costs", response_class=HTMLResponse)
def costs_partial(request: Request, session: DbSession, kind: FilterParam = "all") -> HTMLResponse:
    return render(request, "partials/costs_table.html", **_table_context(session, kind))


@router.get("/partials/sync-status", response_class=HTMLResponse)
def sync_status(request: Request, session: DbSession) -> HTMLResponse:
    """The "last synchronization" chip; it polls itself while a synchronization is running."""
    return render(request, "partials/sync_status.html", **_sync_context(request, session))


def _message(result: SyncResult | None) -> str:
    if result is None:
        return "Synchronizacja z KSeF już trwa"
    if not result.ok:
        return result.problems[0]
    if result.new == 0:
        return "Brak nowych faktur w KSeF"
    word = "nową fakturę" if result.new == 1 else "nowych faktur"
    suffix = f", {len(result.problems)} do sprawdzenia" if result.problems else ""
    return f"Pobrano {result.new} {word} z KSeF{suffix}"


@router.post("/partials/costs/fetch", response_class=HTMLResponse)
def costs_fetch(request: Request, session: DbSession) -> HTMLResponse:
    """The Fetch button: run a synchronization now and return the refreshed table."""
    coordinator: SyncCoordinator | None = request.app.state.sync
    result = coordinator.run("manual") if coordinator else None
    if coordinator is None:
        message = "KSeF nie jest dostępny w tym trybie"
    else:
        message = _message(result)
        session.expire_all()  # the sync used its own session; reread what it stored
    response = render(
        request,
        "partials/costs_table.html",
        new_numbers=result.new_numbers if result and result.ok else (),
        **_table_context(session, "all"),
    )
    response.headers["HX-Trigger"] = json.dumps({"toast": message})
    return response
