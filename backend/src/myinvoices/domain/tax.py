"""Monthly obligations of a lump-sum (ryczałt) B2B taxpayer: ZUS, income tax advance and VAT-7.

All rates and rules are configuration (:class:`TaxRules`) and every rule here is **unverified**
until the owner confirms it (docs/03-calculations.md). The output is an estimate for the owner's
own control, never filing advice.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Protocol

from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.invoice import Invoice
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period

PLN = Currency.PLN


class ObligationKind(StrEnum):
    ZUS = "zus"
    INCOME_TAX = "income_tax"
    VAT7 = "vat7"


OBLIGATION_ORDER = (ObligationKind.ZUS, ObligationKind.INCOME_TAX, ObligationKind.VAT7)


@dataclass(frozen=True, slots=True)
class ObligationPart:
    """A line of an obligation's breakdown, e.g. the social part of the ZUS contribution."""

    label: str
    amount: Money


@dataclass(frozen=True, slots=True)
class ZusEntry:
    """ZUS contributions valid from ``effective_from`` until the next entry (owner-entered)."""

    effective_from: Period
    social: Money
    health: Money
    labor_fund: Money = Money.zero(PLN)  # noqa: RUF009 - Money is immutable

    @property
    def total(self) -> Money:
        return self.social + self.health + self.labor_fund


@dataclass(frozen=True, slots=True)
class Obligation:
    kind: ObligationKind
    amount: Money
    due_date: date
    payee_account: str | None = None
    parts: tuple[ObligationPart, ...] = ()

    @property
    def payable(self) -> Money:
        """What is actually to be paid; a negative VAT balance is an overpayment, not a payment."""
        return self.amount if self.amount.amount > 0 else Money.zero(self.amount.currency)


@dataclass(frozen=True, slots=True)
class TaxRules:
    """Tax conditions as configuration. ``verified`` stays False until the owner confirms them."""

    income_tax_rate: Decimal
    zus_monthly: Money
    vat_deduction_percent: Decimal = Decimal(100)
    zus_due_day: int = 20
    income_tax_due_day: int = 20
    vat7_due_day: int = 25
    zus_schedule: tuple[ZusEntry, ...] = ()
    round_income_tax: bool = True
    round_vat: bool = True
    verified: bool = False

    def __post_init__(self) -> None:
        for name in ("income_tax_rate", "vat_deduction_percent"):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not Decimal(0) <= value <= Decimal(100):
                raise ValueError(f"{name} must be a Decimal between 0 and 100")
        for day in (self.zus_due_day, self.income_tax_due_day, self.vat7_due_day):
            if not 1 <= day <= 28:
                raise ValueError("due days must be between 1 and 28")


def zus_entry_for(rules: TaxRules, period: Period) -> ZusEntry | None:
    """The latest ZUS entry effective in ``period`` (None when no schedule applies)."""
    applicable = [e for e in rules.zus_schedule if e.effective_from <= period]
    return max(applicable, key=lambda e: e.effective_from, default=None)


# Clearly labelled sample conditions, NOT the owner's real ones.
SAMPLE_RULES = TaxRules(
    income_tax_rate=Decimal(12),
    zus_monthly=Money.of("2400.00", PLN),
    verified=False,
)


def next_business_day(day: date) -> date:
    """Move a weekend date to Monday. Public holidays are not modelled yet (unverified)."""
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def due_date(period: Period, day: int) -> date:
    """Day ``day`` of the month after ``period``, moved off weekends."""
    following = period.next
    return next_business_day(date(following.year, following.month, day))


class TaxEngine(Protocol):
    """Computes a period's obligations from its issued invoices and cost invoices."""

    def compute(
        self,
        period: Period,
        invoices: Sequence[Invoice],
        costs: Sequence[CostInvoice],
    ) -> tuple[Obligation, ...]: ...


class LumpSumTaxEngine:
    """ZUS (fixed), income tax advance (rate x net revenue) and VAT-7 (output - input VAT)."""

    def __init__(
        self, rules: TaxRules, payee_accounts: Mapping[ObligationKind, str] | None = None
    ) -> None:
        self.rules = rules
        self._accounts = dict(payee_accounts or {})

    def compute(
        self,
        period: Period,
        invoices: Sequence[Invoice],
        costs: Sequence[CostInvoice],
    ) -> tuple[Obligation, ...]:
        rules = self.rules
        revenue = Money.sum((i.totals.net for i in invoices), PLN)
        output_vat = Money.sum((i.totals.vat for i in invoices), PLN)
        input_vat = Money.sum((c.deductible_vat for c in costs), PLN)

        # The advance and the VAT balance are rounded to full zloty, like inFakt does (verified for
        # the advance on the owner's October figures); ZUS keeps its grosze.
        income_tax = (revenue * rules.income_tax_rate / 100).rounded(
            0 if rules.round_income_tax else 2
        )
        vat7 = (output_vat - input_vat).rounded(0 if rules.round_vat else 2)
        zus = zus_entry_for(rules, period)
        zus_amount = zus.total if zus else rules.zus_monthly.rounded(2)
        amounts = {
            ObligationKind.ZUS: (zus_amount, rules.zus_due_day),
            ObligationKind.INCOME_TAX: (income_tax, rules.income_tax_due_day),
            ObligationKind.VAT7: (vat7, rules.vat7_due_day),
        }
        parts: dict[ObligationKind, tuple[ObligationPart, ...]] = {}
        if zus:
            parts[ObligationKind.ZUS] = (
                ObligationPart("Składki społeczne", zus.social),
                ObligationPart("Składki zdrowotne", zus.health),
                ObligationPart("Fundusz pracy", zus.labor_fund),
            )
        return tuple(
            Obligation(
                kind,
                amounts[kind][0],
                due_date(period, amounts[kind][1]),
                self._accounts.get(kind),
                parts.get(kind, ()),
            )
            for kind in OBLIGATION_ORDER
        )
