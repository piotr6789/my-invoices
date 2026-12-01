"""Contractor (buyer) management and the seller settings."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from myinvoices.services.errors import ServiceError
from myinvoices.services.settings import SettingsService
from myinvoices.web.deps import DbSession
from myinvoices.web.render import render

router = APIRouter(include_in_schema=False)

SELLER_FIELDS = (
    "name",
    "nip",
    "address",
    "phone",
    "bank_name",
    "swift",
    "bank_account",
    "payment_term_days",
)


def _service(request: Request, session: DbSession) -> SettingsService:
    return SettingsService(session, request.app.state.clock)


async def _fields(request: Request, names: tuple[str, ...]) -> dict[str, str]:
    raw = await request.form()
    return {name: str(raw.get(name, "")) for name in names}


def _redirect(path: str, flash: str) -> RedirectResponse:
    return RedirectResponse(f"{path}?flash={flash}", status_code=303)


# ---- contractors -------------------------------------------------------------------------------


@router.get("/contractors", response_class=HTMLResponse)
def contractors_page(request: Request, session: DbSession) -> HTMLResponse:
    return render(
        request,
        "pages/contractors.html",
        active="contractors",
        page_title="Kontrahenci",
        items=_service(request, session).list_contractors(),
    )


@router.get("/contractors/new", response_class=HTMLResponse)
def contractor_new(request: Request) -> HTMLResponse:
    return render(
        request,
        "pages/contractor_form.html",
        active="contractors",
        page_title="Nowy kontrahent",
        values={"name": "", "nip": "", "address": ""},
        record=None,
        errors=[],
    )


@router.post("/contractors", response_model=None)
async def contractor_create(
    request: Request, session: DbSession
) -> HTMLResponse | RedirectResponse:
    values = await _fields(request, ("name", "nip", "address"))
    try:
        _service(request, session).add_contractor(**values)
    except ServiceError as error:
        session.rollback()
        return render(
            request,
            "pages/contractor_form.html",
            status_code=400,
            active="contractors",
            page_title="Nowy kontrahent",
            values=values,
            record=None,
            errors=error.messages,
        )
    session.commit()
    return _redirect("/contractors", "contractor_saved")


@router.get("/contractors/{contractor_id}/edit", response_class=HTMLResponse)
def contractor_edit(request: Request, session: DbSession, contractor_id: int) -> HTMLResponse:
    record = _service(request, session).get_contractor(contractor_id)
    if record is None:
        return render(
            request, "pages/not_found.html", status_code=404, active="contractors",
            page_title="Nie znaleziono",
        )  # fmt: skip
    c = record.contractor
    return render(
        request,
        "pages/contractor_form.html",
        active="contractors",
        page_title="Edycja kontrahenta",
        values={"name": c.name, "nip": c.nip.digits, "address": c.address},
        record=record,
        errors=[],
    )


@router.post("/contractors/{contractor_id}", response_model=None)
async def contractor_update(
    request: Request, session: DbSession, contractor_id: int
) -> HTMLResponse | RedirectResponse:
    values = await _fields(request, ("name", "nip", "address"))
    service = _service(request, session)
    try:
        service.update_contractor(contractor_id, **values)
    except ServiceError as error:
        session.rollback()
        return render(
            request,
            "pages/contractor_form.html",
            status_code=400,
            active="contractors",
            page_title="Edycja kontrahenta",
            values=values,
            record=service.get_contractor(contractor_id),
            errors=error.messages,
        )
    session.commit()
    return _redirect("/contractors", "contractor_saved")


@router.post("/contractors/{contractor_id}/delete", response_model=None)
def contractor_delete(
    request: Request, session: DbSession, contractor_id: int
) -> HTMLResponse | RedirectResponse:
    service = _service(request, session)
    try:
        service.delete_contractor(contractor_id)
    except ServiceError as error:
        session.rollback()
        return render(
            request,
            "pages/contractors.html",
            status_code=400,
            active="contractors",
            page_title="Kontrahenci",
            items=service.list_contractors(),
            errors=error.messages,
        )
    session.commit()
    return _redirect("/contractors", "contractor_deleted")


# ---- seller settings ---------------------------------------------------------------------------


def _seller_values(service: SettingsService) -> dict[str, str]:
    seller = service.seller()
    if seller is None:
        return dict.fromkeys(SELLER_FIELDS, "") | {"payment_term_days": "14"}
    return {
        "name": seller.name,
        "nip": seller.nip.digits,
        "address": seller.address,
        "phone": seller.phone,
        "bank_name": seller.bank_name,
        "swift": seller.swift,
        "bank_account": seller.bank_account,
        "payment_term_days": str(seller.payment_term_days),
    }


@router.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, session: DbSession) -> HTMLResponse:
    service = _service(request, session)
    return render(
        request,
        "pages/settings.html",
        active="settings",
        page_title="Ustawienia",
        values=_seller_values(service),
        configured=service.seller() is not None,
        errors=[],
    )


@router.post("/settings", response_model=None)
async def settings_save(request: Request, session: DbSession) -> HTMLResponse | RedirectResponse:
    values = await _fields(request, SELLER_FIELDS)
    service = _service(request, session)
    try:
        service.save_seller(**values)
    except ServiceError as error:
        session.rollback()
        return render(
            request,
            "pages/settings.html",
            status_code=400,
            active="settings",
            page_title="Ustawienia",
            values=values,
            configured=service.seller() is not None,
            errors=error.messages,
        )
    session.commit()
    return _redirect("/settings", "settings_saved")
