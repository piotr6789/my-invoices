"""Settings for the tax conditions: rate, ZUS schedule, payee accounts, VAT deduction rules."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from myinvoices.db.tax_repositories import (
    ContributionPaymentRepository,
    DeductionRuleRepository,
    PayeeAccountRepository,
    TaxSettingsRepository,
    ZusRepository,
)
from myinvoices.domain.tax import OBLIGATION_ORDER, ObligationKind
from myinvoices.services.errors import ServiceError
from myinvoices.services.tax_settings import TaxSettingsService
from myinvoices.web.deps import DbSession, keep_form
from myinvoices.web.render import render
from myinvoices.web.routes_month import OBLIGATION_TITLES

router = APIRouter(include_in_schema=False, dependencies=[Depends(keep_form)])

Field = Annotated[str, Form()]


def _page(
    request: Request, session: DbSession, errors: list[str] | None = None, status_code: int = 200
) -> HTMLResponse:
    rate, deduction = TaxSettingsRepository(session).get()
    return render(
        request,
        "pages/tax_settings.html",
        status_code=status_code,
        active="settings",
        page_title="Podatki",
        errors=errors or [],
        rate=format(rate.normalize(), "f"),
        deduction=format(deduction.normalize(), "f"),
        zus=list(reversed(ZusRepository(session).all())),
        payments=list(reversed(ContributionPaymentRepository(session).all())),
        accounts=PayeeAccountRepository(session).all(),
        kinds=[(kind, OBLIGATION_TITLES[kind][0]) for kind in OBLIGATION_ORDER],
        excluded_lines=DeductionRuleRepository(session).excluded_lines(),
        rules=sorted(
            (nip, percent, DeductionRuleRepository(session).notes().get(nip, ""))
            for nip, percent in DeductionRuleRepository(session).all().items()
        ),
    )


def _done(flash: str = "settings_saved") -> RedirectResponse:
    return RedirectResponse(f"/settings/taxes?flash={flash}", status_code=303)


def _fail(request: Request, session: DbSession, error: ServiceError) -> HTMLResponse:
    session.rollback()
    return _page(request, session, [str(error)], 400)


@router.get("/settings/taxes", response_class=HTMLResponse)
def tax_page(request: Request, session: DbSession) -> HTMLResponse:
    return _page(request, session)


@router.post("/settings/taxes/rates", response_model=None)
def save_rates(
    request: Request, session: DbSession, rate: Field, deduction: Field
) -> HTMLResponse | RedirectResponse:
    try:
        TaxSettingsService(session).save_rates(rate, deduction)
    except ServiceError as error:
        return _fail(request, session, error)
    return _done()


@router.post("/settings/taxes/accounts", response_model=None)
def save_accounts(
    request: Request,
    session: DbSession,
    zus: Annotated[str, Form()] = "",
    income_tax: Annotated[str, Form()] = "",
    vat7: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    try:
        TaxSettingsService(session).save_accounts(
            {
                ObligationKind.ZUS: zus,
                ObligationKind.INCOME_TAX: income_tax,
                ObligationKind.VAT7: vat7,
            }
        )
    except ServiceError as error:
        return _fail(request, session, error)
    complete = all(value.strip() for value in (zus, income_tax, vat7))
    return _done("settings_saved" if complete else "accounts_partial")


@router.post("/settings/taxes/zus", response_model=None)
def save_zus(
    request: Request,
    session: DbSession,
    month: Field,
    social: Field,
    health: Field,
    labor_fund: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    try:
        TaxSettingsService(session).save_zus(month, social, health, labor_fund)
    except ServiceError as error:
        return _fail(request, session, error)
    return _done()


@router.post("/settings/taxes/zus/delete", response_model=None)
def delete_zus(
    request: Request, session: DbSession, month: Field
) -> HTMLResponse | RedirectResponse:
    try:
        TaxSettingsService(session).delete_zus(month)
    except ServiceError as error:
        return _fail(request, session, error)
    return _done("deleted")


@router.post("/settings/taxes/payments", response_model=None)
def add_payment(
    request: Request,
    session: DbSession,
    paid_on: Field,
    social: Annotated[str, Form()] = "",
    health: Annotated[str, Form()] = "",
    labor_fund: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    try:
        TaxSettingsService(session).add_payment(paid_on, social, health, labor_fund)
    except ServiceError as error:
        return _fail(request, session, error)
    return _done()


@router.post("/settings/taxes/payments/delete", response_model=None)
def delete_payment(session: DbSession, payment_id: Annotated[int, Form()]) -> RedirectResponse:
    TaxSettingsService(session).delete_payment(payment_id)
    return _done("deleted")


@router.post("/settings/taxes/rules", response_model=None)
def save_rule(
    request: Request,
    session: DbSession,
    seller_nip: Field,
    percent: Field,
    note: Annotated[str, Form()] = "",
    excluded_line: Annotated[str, Form()] = "",
) -> HTMLResponse | RedirectResponse:
    try:
        TaxSettingsService(session).save_rule(seller_nip, percent, note, excluded_line)
    except ServiceError as error:
        return _fail(request, session, error)
    return _done()


@router.post("/settings/taxes/rules/delete", response_model=None)
def delete_rule(session: DbSession, seller_nip: Field) -> RedirectResponse:
    TaxSettingsService(session).delete_rule(seller_nip)
    return _done("deleted")
