"""Monthly obligations of a lump-sum (ryczałt) B2B taxpayer: ZUS, income tax advance and VAT-7.

All rates and rules are configuration (:class:`TaxRules`) and every rule here is **unverified**
until the owner confirms it (docs/03-calculations.md). The output is an estimate for the owner's
own control, never filing advice.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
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
class ContributionPayment:
    """A ZUS payment the owner actually made (taken from the eZUS history).

    Social contributions reduce the revenue of the month in which they were paid, health ones by
    half (``TaxRules.health_deduction_percent``); the Labour Fund is not deductible. An annual
    health settlement is simply a payment with a larger ``health`` amount.
    """

    paid_on: date
    social: Money
    health: Money
    labor_fund: Money = Money.zero(PLN)  # noqa: RUF009 - Money is immutable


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
    # Actual payments; a month that has any is deducted from them, other months from the schedule.
    contributions_paid: tuple[ContributionPayment, ...] = ()
    # Input VAT left over from the previous month, deducted from this month's balance.
    vat_carried_forward: Money = Money.zero(PLN)  # noqa: RUF009 - Money is immutable
    round_income_tax: bool = True
    round_vat: bool = True
    # inFakt rounds the taxable base of every rate to whole zloty (half up) before the rate.
    round_income_base: bool = True
    # Contributions paid in a month reduce that month's revenue; by default the previous month's ZUS
    # (due on the 20th) counts as paid in this month. Social in full, health at the share below.
    deduct_previous_month_zus: bool = True
    health_deduction_percent: Decimal = Decimal(50)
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


def _easter_sunday(year: int) -> date:
    """Gregorian Easter (anonymous computus)."""
    a, b, c = year % 19, year // 100, year % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    leap = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    month, day = divmod(h + leap - 7 * ((a + 11 * h + 22 * leap) // 451) + 114, 31)
    return date(year, month, day + 1)


def is_public_holiday(day: date) -> bool:
    """Polish statutory days off; Christmas Eve is one since 2025."""
    fixed = {(1, 1), (1, 6), (5, 1), (5, 3), (8, 15), (11, 1), (11, 11), (12, 25), (12, 26)}
    if day.year >= 2025:
        fixed.add((12, 24))
    easter = _easter_sunday(day.year)
    movable = {easter + timedelta(days=offset) for offset in (0, 1, 49, 60)}
    return (day.month, day.day) in fixed or day in movable


def next_business_day(day: date) -> date:
    """Move a weekend or public holiday to the next working day."""
    while day.weekday() >= 5 or is_public_holiday(day):
        day += timedelta(days=1)
    return day


def due_date(period: Period, day: int) -> date:
    """Day ``day`` of the month after ``period``, moved off weekends and holidays."""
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
        output_vat = Money.sum((i.totals.vat for i in invoices), PLN)
        input_vat = Money.sum((c.deductible_vat for c in costs), PLN)

        # The advance and the VAT balance are rounded to full zloty, like inFakt does (verified for
        # the advance on the owner's October figures); ZUS keeps its grosze.
        income_tax, income_parts = self._income_tax(period, invoices)
        # JPK_V7 declares output and input VAT in whole zloty each and subtracts those.
        digits = 0 if rules.round_vat else 2
        carried = rules.vat_carried_forward.rounded(digits)
        vat7 = output_vat.rounded(digits) - input_vat.rounded(digits) - carried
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
        if not carried.is_zero():
            parts[ObligationKind.VAT7] = (
                ObligationPart("Nadwyżka z poprzedniego miesiąca", carried),
            )
        if income_parts:
            parts[ObligationKind.INCOME_TAX] = income_parts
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

    # -- lump-sum income tax, modelled on inFakt's monthly statement (docs/03-calculations.md) ----

    def _income_tax(
        self, period: Period, invoices: Sequence[Invoice]
    ) -> tuple[Money, tuple[ObligationPart, ...]]:
        rules = self.rules
        revenue: dict[Decimal, Money] = {}
        for invoice in invoices:
            for rate, net in invoice.revenue_by_rate(rules.income_tax_rate).items():
                revenue[rate] = revenue.get(rate, Money.zero(PLN)) + net
        total = Money.sum(revenue.values(), PLN)
        social, health = self._paid_contributions(period)
        social_by_rate = _split_proportionally(social, revenue)
        health_by_rate = _split_proportionally(health, revenue)

        tax = Money.zero(PLN)
        parts: list[ObligationPart] = []
        for rate in sorted(revenue, reverse=True):
            base = revenue[rate] - social_by_rate[rate] - health_by_rate[rate]
            if base.amount < 0:
                base = Money.zero(PLN)
            if rules.round_income_base:
                base = Money(base.amount.quantize(Decimal(1), ROUND_HALF_UP), PLN)
            part = (base * rate / 100).rounded(2)
            tax += part
            parts.append(ObligationPart(f"Ryczałt {rate.normalize():f}% od {base}", part))
        if total.is_zero():
            return Money.zero(PLN), ()
        return tax.rounded(0 if rules.round_income_tax else 2), tuple(parts)

    def _paid_contributions(self, period: Period) -> tuple[Money, Money]:
        """Social and health contributions that reduce this month's revenue."""
        zero = Money.zero(PLN)
        paid = [p for p in self.rules.contributions_paid if period.contains(p.paid_on)]
        if paid:
            social = Money.sum((p.social for p in paid), PLN)
            health = Money.sum((p.health for p in paid), PLN)
            return social, (health * self.rules.health_deduction_percent / 100).rounded(2)
        if not self.rules.deduct_previous_month_zus:
            return zero, zero
        entry = zus_entry_for(self.rules, period.previous)
        if entry is None:
            return zero, zero
        health = entry.health * self.rules.health_deduction_percent / 100
        return entry.social, health.rounded(2)


def _split_proportionally(amount: Money, weights: Mapping[Decimal, Money]) -> dict[Decimal, Money]:
    """Share ``amount`` between the rates by revenue; grosze left over go to the largest rate."""
    total = Money.sum(weights.values(), PLN)
    zero = Money.zero(PLN)
    if amount.is_zero() or total.amount <= 0:
        return dict.fromkeys(weights, zero)
    shares = {rate: (amount * (w.amount / total.amount)).rounded(2) for rate, w in weights.items()}
    largest = max(weights, key=lambda r: weights[r].amount)
    shares[largest] += amount - Money.sum(shares.values(), PLN)
    return shares
