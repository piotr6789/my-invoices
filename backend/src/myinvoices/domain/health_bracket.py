"""Where the year's revenue stands against the health contribution brackets (lump-sum taxpayer).

For a lump-sum taxpayer the monthly health contribution depends on the revenue of the year: below
the first threshold the first bracket applies, up to the second the second, above it the third.
The tracker tells how far the owner is from the next threshold and when a run-rate would cross it,
so a jump of the contribution is never a surprise. Crossing a threshold is settled once a year
with ZUS (the owner's accountant: April of the following year); the settlement itself is read
from eZUS, never computed here.

Amounts are configuration (``BracketRules``); the 2026 values come from the owner's accountant and
the first bracket is derived from the same base (60%), see ``docs/03-calculations.md``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from decimal import Decimal

from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period

PLN = Currency.PLN


@dataclass(frozen=True, slots=True)
class HealthBracket:
    name: str
    up_to: Money | None  # revenue limit of the bracket; None for the open top bracket
    monthly: Money  # monthly health contribution in this bracket


@dataclass(frozen=True, slots=True)
class BracketRules:
    year: int
    brackets: tuple[HealthBracket, ...]
    verified: bool

    def __post_init__(self) -> None:
        limits = [b.up_to for b in self.brackets[:-1]]
        if len(self.brackets) < 2 or any(limit is None for limit in limits):
            raise ValueError("every bracket but the last needs a revenue limit")
        if self.brackets[-1].up_to is not None:
            raise ValueError("the last bracket must be open")


def _pln(value: str) -> Money:
    return Money(Decimal(value), PLN)


# 2026: II (100% of the base) and III (180%) quoted by the owner's accountant; I (60%) derived.
RULES_2026 = BracketRules(
    year=2026,
    brackets=(
        HealthBracket("I", _pln("60000"), _pln("498.35")),
        HealthBracket("II", _pln("300000"), _pln("830.58")),
        HealthBracket("III", None, _pln("1495.04")),
    ),
    verified=False,
)
RULES_BY_YEAR = {RULES_2026.year: RULES_2026}


@dataclass(frozen=True, slots=True)
class ThresholdStatus:
    year: int
    revenue: Money
    bracket: HealthBracket
    next_bracket: HealthBracket | None
    threshold: Money | None  # revenue at which the next bracket starts
    remaining: Money | None  # revenue left before the threshold (None in the top bracket)
    progress: Decimal  # percent of the way from the bracket's start to its limit, 0..100
    monthly_difference: Money | None  # extra monthly contribution after crossing
    crossing: Period | None  # month in which the run-rate crosses the threshold
    verified: bool

    @property
    def in_top_bracket(self) -> bool:
        return self.next_bracket is None


def bracket_for(rules: BracketRules, revenue: Money) -> tuple[HealthBracket, HealthBracket | None]:
    """The bracket the revenue falls into and the one after it."""
    for index, bracket in enumerate(rules.brackets):
        if bracket.up_to is None or revenue <= bracket.up_to:
            following = rules.brackets[index + 1] if index + 1 < len(rules.brackets) else None
            return bracket, following
    raise AssertionError("the last bracket is open")  # pragma: no cover


def assess(
    rules: BracketRules, revenue_by_month: dict[int, Money], through: Period
) -> ThresholdStatus:
    """Status after the months up to and including ``through``.

    ``revenue_by_month`` maps month number to net revenue. The projection extrapolates the average
    monthly revenue of the months so far (a month without revenue still counts as elapsed).
    """
    if through.year > rules.year:
        months = list(range(1, 13))
    elif through.year == rules.year:
        months = list(range(1, through.month + 1))
    else:
        months = []
    revenue = Money.sum((revenue_by_month.get(m, Money.zero(PLN)) for m in months), PLN)
    bracket, following = bracket_for(rules, revenue)
    if bracket.up_to is None or following is None:
        return ThresholdStatus(
            rules.year, revenue, bracket, None, None, None, Decimal(100), None, None, rules.verified
        )
    index = rules.brackets.index(bracket)
    start = rules.brackets[index - 1].up_to if index > 0 else None
    base = start.amount if start is not None else Decimal(0)
    span = bracket.up_to.amount - base
    progress = ((revenue.amount - base) / span * 100) if span else Decimal(100)
    remaining = bracket.up_to - revenue
    difference = following.monthly - bracket.monthly
    crossing = _crossing(revenue, remaining, len(months), through, rules.year)
    return ThresholdStatus(
        rules.year,
        revenue,
        bracket,
        following,
        bracket.up_to,
        remaining,
        max(Decimal(0), min(Decimal(100), progress)).quantize(Decimal("0.1")),
        difference,
        crossing,
        rules.verified,
    )


def _crossing(
    revenue: Money, remaining: Money, elapsed: int, through: Period, year: int
) -> Period | None:
    if elapsed == 0 or revenue.amount <= 0:
        return None
    average = revenue.amount / elapsed
    months_needed = math.ceil(remaining.amount / average)
    crossing = through.add_months(max(months_needed, 1))
    return crossing if crossing.year == year else None
