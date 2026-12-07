"""Owner-editable tax conditions: rate, default deduction, ZUS, payee accounts, seller rules.

Everything here is configuration the owner enters; none of it is hard-coded tax advice and none of
it (especially the payee accounts) is ever written to git.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy.orm import Session

from myinvoices.db.tax_repositories import (
    ContributionPaymentRepository,
    DeductionRuleRepository,
    PayeeAccountRepository,
    TaxSettingsRepository,
    ZusRepository,
)
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.domain.tax import ContributionPayment, ObligationKind, ZusEntry
from myinvoices.services.errors import ServiceError

NBSP = chr(0xA0)


def parse_decimal(raw: str, label: str) -> Decimal:
    text = raw.strip().replace(NBSP, "").replace(" ", "").replace(",", ".").rstrip("%")
    try:
        value = Decimal(text)
    except InvalidOperation as error:
        raise ServiceError(f"{label}: wpisz liczbę") from error
    if not value.is_finite():
        raise ServiceError(f"{label}: wpisz liczbę")
    return value


def _percent(raw: str, label: str) -> Decimal:
    value = parse_decimal(raw, label)
    if not Decimal(0) <= value <= Decimal(100):
        raise ServiceError(f"{label}: wartość między 0 a 100")
    return value


def _money(raw: str, label: str) -> Money:
    value = parse_decimal(raw or "0", label)
    if value < 0:
        raise ServiceError(f"{label}: kwota nie może być ujemna")
    return Money.of(value.quantize(Decimal("0.01")), Currency.PLN)


class TaxSettingsService:
    def __init__(self, session: Session) -> None:
        self.settings = TaxSettingsRepository(session)
        self.zus = ZusRepository(session)
        self.accounts = PayeeAccountRepository(session)
        self.rules = DeductionRuleRepository(session)
        self.payments = ContributionPaymentRepository(session)

    def save_rates(self, income_tax_rate: str, default_deduction: str) -> None:
        rate = _percent(income_tax_rate, "Stawka ryczałtu")
        deduction = _percent(default_deduction, "Domyślne odliczenie VAT")
        self.settings.save(rate, deduction)

    def save_accounts(self, accounts: dict[ObligationKind, str]) -> None:
        for kind, account in accounts.items():
            cleaned = " ".join(account.split())
            if len(cleaned) > 60:
                raise ServiceError("Numer konta jest za długi")
            self.accounts.set(kind, cleaned)

    def save_zus(self, month: str, social: str, health: str, labor_fund: str) -> None:
        try:
            period = Period.parse(month)
        except ValueError as error:
            raise ServiceError("ZUS: podaj miesiąc w formacie RRRR-MM") from error
        self.zus.save(
            ZusEntry(
                period,
                _money(social, "Składki społeczne"),
                _money(health, "Składka zdrowotna"),
                _money(labor_fund, "Fundusz Pracy"),
            )
        )

    def delete_zus(self, month: str) -> None:
        try:
            self.zus.delete(Period.parse(month))
        except ValueError as error:
            raise ServiceError("ZUS: podaj miesiąc w formacie RRRR-MM") from error

    def add_payment(self, paid_on: str, social: str, health: str, labor_fund: str) -> None:
        try:
            day = date.fromisoformat(paid_on.strip())
        except ValueError as error:
            raise ServiceError("Data wpłaty: podaj datę w formacie RRRR-MM-DD") from error
        payment = ContributionPayment(
            day,
            _money(social, "Składki społeczne"),
            _money(health, "Składka zdrowotna"),
            _money(labor_fund, "Fundusz Pracy"),
        )
        if payment.social.is_zero() and payment.health.is_zero() and payment.labor_fund.is_zero():
            raise ServiceError("Wpisz kwotę przynajmniej jednej składki")
        self.payments.add(payment)

    def delete_payment(self, payment_id: int) -> None:
        self.payments.delete(payment_id)

    def save_rule(self, seller_nip: str, percent: str, note: str, excluded_line: str = "") -> None:
        digits = "".join(ch for ch in seller_nip if ch.isdigit())
        if len(digits) != 10:
            raise ServiceError("NIP sprzedawcy musi mieć 10 cyfr")
        value = _percent(percent, "Procent odliczenia")
        self.rules.set(digits, value, note[:200], excluded_line[:100])

    def delete_rule(self, seller_nip: str) -> None:
        self.rules.delete(seller_nip)
