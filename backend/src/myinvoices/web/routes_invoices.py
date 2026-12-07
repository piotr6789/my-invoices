"""Invoice list, editor, issuing and detail pages."""

from __future__ import annotations

from decimal import Decimal
from threading import Lock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from myinvoices.db.repositories import InvoiceRecord, InvoiceRepository
from myinvoices.domain.period import Period
from myinvoices.domain.vat import VAT_RATES
from myinvoices.integrations.ksef.qr import verification_url
from myinvoices.pdf.invoice_pdf import render_invoice_pdf
from myinvoices.services.errors import ServiceError
from myinvoices.services.invoicing import InvoiceInput, InvoicingService, LineInput
from myinvoices.services.ksef_send import KsefSendService
from myinvoices.services.settings import SettingsService
from myinvoices.web.deps import DbSession, Today, keep_form
from myinvoices.web.forms import (
    INCOME_TAX_RATES,
    LineRow,
    ParsedInvoiceForm,
    format_price,
    parse_invoice_form,
    rows_from_form,
    rows_from_input,
    totals_from_rows,
)
from myinvoices.web.render import render

router = APIRouter(include_in_schema=False)

_SEND_LOCK = Lock()  # one submission at a time: a double click must not send twice

PeriodParam = Annotated[str, Query(pattern=r"^(\d{4}-\d{2})?$")]
IdParam = Annotated[str, Query(pattern=r"^\d*$")]
StatusParam = Annotated[str, Query(pattern="^(draft|issued)?$")]


def _invoicing(request: Request, session: DbSession) -> InvoicingService:
    return InvoicingService(session, request.app.state.clock)


def _settings(request: Request, session: DbSession) -> SettingsService:
    return SettingsService(session, request.app.state.clock)


def _ksef(request: Request, session: DbSession) -> KsefSendService:
    client = request.app.state.ksef_client
    if client is None:
        raise ServiceError("KSeF nie jest dostępny w tym trybie")
    return KsefSendService(session, client, request.app.state.clock)


def _redirect(path: str, flash: str) -> RedirectResponse:
    return RedirectResponse(f"{path}?flash={flash}", status_code=303)


def _not_found(request: Request) -> HTMLResponse:
    return render(
        request,
        "pages/not_found.html",
        status_code=404,
        active="invoices",
        page_title="Nie znaleziono",
    )


# ---- list --------------------------------------------------------------------------------------


def _list_context(
    request: Request, session: DbSession, period: str, contractor: str, status: str
) -> dict[str, Any]:
    service = _invoicing(request, session)
    records = service.search(
        Period.parse(period) if period else None,
        int(contractor) if contractor else None,
        status or None,
    )
    return {
        "items": records,
        "months": service.months_with_invoices(),
        "contractors": _settings(request, session).list_contractors(),
        "selected_period": period,
        "selected_contractor": contractor,
        "selected_status": status,
    }


@router.get("/invoices", response_class=HTMLResponse)
def invoices_page(
    request: Request,
    session: DbSession,
    period: PeriodParam = "",
    contractor: IdParam = "",
    status: StatusParam = "",
) -> HTMLResponse:
    return render(
        request,
        "pages/invoices.html",
        active="invoices",
        page_title="Faktury",
        **_list_context(request, session, period, contractor, status),
    )


@router.get("/partials/invoices", response_class=HTMLResponse)
def invoices_partial(
    request: Request,
    session: DbSession,
    period: PeriodParam = "",
    contractor: IdParam = "",
    status: StatusParam = "",
) -> HTMLResponse:
    return render(
        request,
        "partials/invoices_table.html",
        **_list_context(request, session, period, contractor, status),
    )


# ---- editor ------------------------------------------------------------------------------------


def _editor(
    request: Request,
    session: DbSession,
    *,
    form: ParsedInvoiceForm,
    record: InvoiceRecord | None = None,
    errors: list[str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    settings = _settings(request, session)
    contractors = settings.list_contractors()
    selected = next((c for c in contractors if str(c.id) == form.contractor_id), None)
    return render(
        request,
        "pages/invoice_editor.html",
        status_code=status_code,
        active="invoices",
        page_title="Edycja faktury" if record else "Nowa faktura",
        form=form,
        record=record,
        errors=errors if errors is not None else form.errors,
        contractors=contractors,
        contractor=selected,
        totals=totals_from_rows(form.rows),
        vat_options=list(VAT_RATES),
        rate_options=INCOME_TAX_RATES,
        seller_missing=settings.seller() is None,
    )


def _form_from_input(data: InvoiceInput) -> ParsedInvoiceForm:
    return ParsedInvoiceForm(
        rows_from_input(data),
        data,
        issue_date=data.issue_date.isoformat(),
        sale_date=data.sale_date.isoformat(),
        term=str(data.payment_term_days),
        contractor_id=str(data.contractor_id),
    )


def _input_from_record(record: InvoiceRecord) -> InvoiceInput:
    invoice = record.invoice
    return InvoiceInput(
        record.contractor_id,
        invoice.issue_date,
        invoice.sale_date,
        invoice.payment_term_days,
        tuple(
            LineInput(
                ln.name,
                ln.quantity,
                ln.unit,
                ln.unit_net.amount,
                ln.vat_rate.label,
                ln.income_tax_rate,
            )
            for ln in invoice.lines
        ),
    )


@router.get("/invoices/new", response_class=HTMLResponse)
def invoice_new(
    request: Request, session: DbSession, today: Today, contractor: IdParam = ""
) -> HTMLResponse:
    if not contractor:
        return _editor(request, session, form=ParsedInvoiceForm([], None), errors=[])
    try:
        start = _invoicing(request, session).starting_point(int(contractor), today)
    except ServiceError as error:
        return _editor(
            request,
            session,
            form=ParsedInvoiceForm([], None),
            errors=error.messages,
            status_code=404,
        )
    return _editor(request, session, form=_form_from_input(start), errors=[])


async def _submitted(request: Request) -> tuple[ParsedInvoiceForm, str]:
    raw = await request.form()
    form = {k: str(v) for k, v in raw.items()}
    return parse_invoice_form(form), form.get("action", "save")


def _ksef_flash(request: Request, session: DbSession, invoice_id: int, accepted: str) -> str:
    """What to announce after talking to KSeF, by where the invoice ended up."""
    record = _invoicing(request, session).get(invoice_id)
    state = record.ksef.state if record else ""
    return {"pending": "ksef_pending", "rejected": "ksef_rejected"}.get(state, accepted)


async def _save(
    request: Request, session: DbSession, invoice_id: int | None
) -> HTMLResponse | RedirectResponse:
    parsed, action = await _submitted(request)
    record = _invoicing(request, session).get(invoice_id) if invoice_id else None
    if parsed.data is None:
        return _editor(request, session, form=parsed, record=record, status_code=400)
    service = _invoicing(request, session)
    try:
        saved = (
            service.update_draft(invoice_id, parsed.data)
            if invoice_id
            else service.create_draft(parsed.data)
        )
        if action == "issue":
            service.issue(saved.id)
    except ServiceError as error:
        session.rollback()
        return _editor(
            request, session, form=parsed, record=record, errors=error.messages, status_code=400
        )
    session.commit()  # visible before the browser follows the redirect
    flash = "issued" if action == "issue" else "draft_saved"
    return _redirect(f"/invoices/{saved.id}", flash)


@router.post("/invoices", response_model=None)
async def invoice_create(request: Request, session: DbSession) -> HTMLResponse | RedirectResponse:
    return await _save(request, session, None)


def _detail(
    request: Request,
    record: InvoiceRecord,
    errors: list[str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    return render(
        request,
        "pages/invoice_detail.html",
        status_code=status_code,
        active="invoices",
        page_title=f"Faktura {record.invoice.number}",
        record=record,
        invoice=record.invoice,
        totals=record.invoice.totals,
        errors=errors or [],
        ksef_available=request.app.state.ksef_client is not None,
    )


@router.get("/invoices/{invoice_id}", response_class=HTMLResponse)
def invoice_detail(request: Request, session: DbSession, invoice_id: int) -> HTMLResponse:
    record = _invoicing(request, session).get(invoice_id)
    if record is None:
        return _not_found(request)
    if record.invoice.is_issued:
        return _detail(request, record)
    return _editor(
        request, session, form=_form_from_input(_input_from_record(record)), record=record
    )


@router.get("/invoices/{invoice_id}/pdf", response_model=None)
def invoice_pdf(request: Request, session: DbSession, invoice_id: int) -> Response:
    record = _invoicing(request, session).get(invoice_id)
    if record is None:
        return _not_found(request)
    invoice = record.invoice
    if not invoice.is_issued or invoice.number is None:
        return Response(
            "Szkic nie ma jeszcze numeru: wystaw fakturę, aby pobrać PDF", status_code=409
        )
    filename = f"Faktura-{str(invoice.number).replace('/', '-')}.pdf"
    environment = request.app.state.settings.ksef_env
    xml = InvoiceRepository(session).ksef_xml(invoice_id)
    qr_payload = None
    if record.ksef.state == "accepted" and environment != "fake" and xml and invoice.seller:
        qr_payload = verification_url(
            environment, invoice.seller.nip.digits, invoice.issue_date, xml
        )
    return Response(
        render_invoice_pdf(invoice, qr_payload=qr_payload),
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{filename}"'},
    )


@router.post("/invoices/{invoice_id}", response_model=None)
async def invoice_update(
    request: Request, session: DbSession, invoice_id: int
) -> HTMLResponse | RedirectResponse:
    if _invoicing(request, session).get(invoice_id) is None:
        return _not_found(request)
    return await _save(request, session, invoice_id)


@router.post(
    "/invoices/{invoice_id}/correct", response_model=None, dependencies=[Depends(keep_form)]
)
def invoice_correct(
    request: Request,
    session: DbSession,
    today: Today,
    invoice_id: int,
    reason: Annotated[str, Form()] = "",
    kind: Annotated[str, Form(pattern="^(mistake|change)$")] = "mistake",
    zero: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    service = _invoicing(request, session)
    record = service.get(invoice_id)
    if record is None:
        return _not_found(request)
    try:
        draft = service.start_correction(
            invoice_id, reason, mistake=kind == "mistake", today=today, to_zero=zero == "yes"
        )
    except ServiceError as error:
        session.rollback()
        return _detail(request, record, error.messages, status_code=400)
    session.commit()
    return _redirect(f"/invoices/{draft.id}", "draft_saved")


@router.get("/invoices/{invoice_id}/ksef/confirm", response_model=None)
def invoice_ksef_confirm(
    request: Request, session: DbSession, today: Today, invoice_id: int
) -> HTMLResponse | RedirectResponse:
    """What is about to leave, before it leaves."""
    record = _invoicing(request, session).get(invoice_id)
    if record is None:
        return _not_found(request)
    if not record.invoice.is_issued or record.ksef.state not in ("none", "rejected"):
        return RedirectResponse(f"/invoices/{invoice_id}", status_code=303)
    return render(
        request,
        "pages/ksef_confirm.html",
        active="invoices",
        page_title="Wysyłka do KSeF",
        record=record,
        invoice=record.invoice,
        totals=record.invoice.totals,
        today=today,
    )


@router.post("/invoices/{invoice_id}/ksef/send", response_model=None)
def invoice_ksef_send(
    request: Request,
    session: DbSession,
    invoice_id: int,
    confirm: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    with _SEND_LOCK:
        record = _invoicing(request, session).get(invoice_id)
        if record is None:
            return _not_found(request)
        if confirm != "yes":
            return RedirectResponse(f"/invoices/{invoice_id}/ksef/confirm", status_code=303)
        try:
            _ksef(request, session).send(invoice_id)
        except ServiceError as error:
            session.rollback()
            return _detail(request, record, error.messages, status_code=400)
        session.commit()
        flash = _ksef_flash(request, session, invoice_id, "ksef_sent")
    return _redirect(f"/invoices/{invoice_id}", flash)


@router.post("/invoices/{invoice_id}/ksef/refresh", response_model=None)
def invoice_ksef_refresh(
    request: Request, session: DbSession, invoice_id: int
) -> HTMLResponse | RedirectResponse:
    record = _invoicing(request, session).get(invoice_id)
    if record is None:
        return _not_found(request)
    try:
        _ksef(request, session).refresh(invoice_id)
    except ServiceError as error:
        session.rollback()
        return _detail(request, record, error.messages, status_code=400)
    session.commit()
    return _redirect(
        f"/invoices/{invoice_id}", _ksef_flash(request, session, invoice_id, "ksef_refreshed")
    )


@router.get("/invoices/{invoice_id}/ksef/upo.xml", response_model=None)
def invoice_upo(request: Request, session: DbSession, invoice_id: int) -> Response:
    record = _invoicing(request, session).get(invoice_id)
    if record is None:
        return _not_found(request)
    if request.app.state.ksef_client is None:
        return _detail(request, record, ["KSeF nie jest dostępny w tym trybie"], status_code=409)
    try:
        upo = _ksef(request, session).upo(invoice_id)
    except ServiceError as error:
        return _detail(request, record, error.messages, status_code=409)
    name = f"UPO-{str(record.invoice.number).replace('/', '-')}.xml"
    return Response(
        upo,
        media_type="application/xml",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


@router.post("/invoices/{invoice_id}/reopen", response_model=None)
def invoice_reopen(
    request: Request,
    session: DbSession,
    invoice_id: int,
    renumber: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    with _SEND_LOCK:  # never while the same invoice may be on its way to KSeF
        service = _invoicing(request, session)
        record = service.get(invoice_id)
        if record is None:
            return _not_found(request)
        try:
            service.reopen(invoice_id, renumber=renumber == "yes")
        except ServiceError as error:
            session.rollback()
            return _detail(request, record, error.messages, status_code=400)
        session.commit()
    return _redirect(f"/invoices/{invoice_id}", "reopened")


@router.post("/invoices/{invoice_id}/delete", response_model=None)
def invoice_delete(
    request: Request, session: DbSession, invoice_id: int
) -> HTMLResponse | RedirectResponse:
    service = _invoicing(request, session)
    record = service.get(invoice_id)
    if record is None:
        return _not_found(request)
    try:
        service.delete_draft(invoice_id)
    except ServiceError as error:
        session.rollback()
        return _editor(
            request,
            session,
            form=_form_from_input(_input_from_record(record)),
            record=record,
            errors=error.messages,
            status_code=400,
        )
    session.commit()
    return _redirect("/invoices", "draft_deleted")


# ---- editor partials ---------------------------------------------------------------------------


@router.post("/partials/invoice-totals", response_class=HTMLResponse)
async def invoice_totals(request: Request) -> HTMLResponse:
    raw = await request.form()
    rows = rows_from_form({k: str(v) for k, v in raw.items()})
    return render(request, "partials/invoice_totals.html", totals=totals_from_rows(rows))


@router.get("/partials/invoice-line", response_class=HTMLResponse)
def invoice_line(request: Request, n: Annotated[int, Query(ge=0, le=49)]) -> HTMLResponse:
    return render(
        request,
        "partials/invoice_line.html",
        n=n,
        row=LineRow(price=format_price(Decimal(0))),
        vat_options=list(VAT_RATES),
        rate_options=INCOME_TAX_RATES,
    )
