"""The yearly lump-sum settlement: figures for PIT-28 and the health contribution settlement.

An estimate for the owner's own control (docs/03-calculations.md). Contributions reduce the revenue
by what was actually paid in the year (social in full, health at a share). The health bracket is
chosen by the year's revenue less the social contributions paid, and the difference between the
year's contribution in that bracket and what was due month by month is settled with ZUS.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from myinvoices.domain.health_bracket import BracketRules, bracket_for
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.tax import next_business_day

PLN = Currency.PLN


@dataclass(frozen=True, slots=True)
class RateLine:
    rate: Decimal
    revenue: Money
    deduction: Money
    base: Money  # whole zloty
    tax: Money


@dataclass(frozen=True, slots=True)
class HealthSettlement:
    bracket: str
    revenue_for_bracket: Money
    yearly: Money  # twelve contributions of that bracket
    already_due: Money  # what the monthly declarations of the year contained
    balance: Money  # positive: to pay; negative: overpaid
    due: date
    verified: bool


@dataclass(frozen=True, slots=True)
class AnnualSettlement:
    year: int
    lines: tuple[RateLine, ...]
    revenue: Money
    social_paid: Money
    health_paid: Money
    health_deducted: Money
    tax: Money  # whole zloty
    advances: Money
    balance: Money  # positive: to pay with PIT-28; negative: overpaid
    due: date
    health: HealthSettlement | None


def _whole(value: Money) -> Money:
    return Money(value.amount.quantize(Decimal(1), ROUND_HALF_UP), PLN)


def settle_year(
    year: int,
    revenue_by_rate: Mapping[Decimal, Money],
    social_paid: Money,
    health_paid: Money,
    advances: Money,
    health_due_monthly: Money,
    brackets: BracketRules | None,
    health_deduction_percent: Decimal = Decimal(50),
) -> AnnualSettlement:
    """``health_due_monthly`` is the sum of the contributions declared for the year's months."""
    revenue = Money.sum(revenue_by_rate.values(), PLN)
    health_deducted = (health_paid * health_deduction_percent / 100).rounded(2)
    deductions = social_paid + health_deducted

    rates = sorted(revenue_by_rate, reverse=True)
    left = deductions
    lines: list[RateLine] = []
    for index, rate in enumerate(rates):
        amount = revenue_by_rate[rate]
        if index == len(rates) - 1:
            share = left
        else:
            share = (deductions * (amount.amount / revenue.amount)).rounded(2)
            left = left - share
        net = amount - share
        taxable = _whole(net) if net.amount > 0 else Money.zero(PLN)
        lines.append(RateLine(rate, amount, share, taxable, (taxable * rate / 100).rounded(2)))
    tax = _whole(Money.sum((line.tax for line in lines), PLN))

    health = None
    if brackets is not None:
        measured = revenue - social_paid
        bracket, _ = bracket_for(brackets, measured)
        yearly = (bracket.monthly * Decimal(12)).rounded(2)
        health = HealthSettlement(
            bracket.name,
            measured,
            yearly,
            health_due_monthly,
            yearly - health_due_monthly,
            next_business_day(date(year + 1, 5, 20)),
            brackets.verified,
        )
    return AnnualSettlement(
        year,
        tuple(lines),
        revenue,
        social_paid,
        health_paid,
        health_deducted,
        tax,
        advances,
        tax - advances,
        next_business_day(date(year + 1, 4, 30)),
        health,
    )
