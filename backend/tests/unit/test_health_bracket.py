from decimal import Decimal

import pytest

from myinvoices.domain.health_bracket import (
    RULES_2026,
    BracketRules,
    HealthBracket,
    assess,
    bracket_for,
)
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period

PLN = Currency.PLN


def pln(value: str) -> Money:
    return Money(Decimal(value), PLN)


def monthly(amount: str, months: int) -> dict[int, Money]:
    return {m: pln(amount) for m in range(1, months + 1)}


def test_the_bracket_follows_the_revenue_and_the_threshold_itself_stays_below() -> None:
    assert bracket_for(RULES_2026, pln("0"))[0].name == "I"
    assert bracket_for(RULES_2026, pln("60000"))[0].name == "I"
    assert bracket_for(RULES_2026, pln("60000.01"))[0].name == "II"
    assert bracket_for(RULES_2026, pln("300000"))[0].name == "II"
    assert bracket_for(RULES_2026, pln("300000.01"))[0].name == "III"


def test_status_in_the_second_bracket_reports_remaining_progress_and_extra_cost() -> None:
    # 10 months of 27 977,20 = 279 772,00 (the owner's real total; the figure is public in docs)
    status = assess(RULES_2026, monthly("27977.20", 10), Period(2026, 10))
    assert status.revenue == pln("279772.00")
    assert status.bracket.name == "II"
    assert status.remaining == pln("20228.00")
    assert status.threshold == pln("300000")
    assert status.monthly_difference == pln("664.46")  # 1 495,04 - 830,58
    assert status.progress == Decimal("91.6")  # (279 772 - 60 000) / 240 000
    assert not status.in_top_bracket


def test_the_run_rate_projects_the_month_the_threshold_is_crossed() -> None:
    status = assess(RULES_2026, monthly("27977.20", 10), Period(2026, 10))
    assert status.crossing == Period(2026, 11)  # 20 228 left, 27 977 per month
    slow = assess(RULES_2026, monthly("10000", 4), Period(2026, 4))  # 40 000 in the first bracket
    assert slow.crossing == Period(2026, 6)  # 20 000 left to the first threshold, 10 000 a month
    quiet = assess(RULES_2026, monthly("1000", 3), Period(2026, 3))
    assert quiet.crossing is None  # would need far more than the rest of the year


def test_above_the_last_threshold_there_is_nothing_left_to_track() -> None:
    status = assess(RULES_2026, monthly("30000", 11), Period(2026, 11))
    assert status.bracket.name == "III"
    assert status.in_top_bracket
    assert status.remaining is None
    assert status.crossing is None
    assert status.progress == Decimal(100)


def test_an_empty_year_is_in_the_first_bracket_with_no_projection() -> None:
    status = assess(RULES_2026, {}, Period(2026, 3))
    assert status.bracket.name == "I"
    assert status.revenue == pln("0")
    assert status.crossing is None
    assert status.progress == Decimal("0.0")


def test_a_finished_year_counts_all_twelve_months_and_ignores_later_ones() -> None:
    revenue = monthly("1000", 12)
    assert assess(RULES_2026, revenue, Period(2027, 3)).revenue == pln("12000")
    assert assess(RULES_2026, revenue, Period(2025, 12)).revenue == pln("0")


def test_rules_need_limits_on_every_bracket_but_the_last() -> None:
    top = HealthBracket("III", None, pln("1"))
    with pytest.raises(ValueError, match="revenue limit"):
        BracketRules(2026, (HealthBracket("I", None, pln("1")), top), verified=False)
    with pytest.raises(ValueError, match="open"):
        BracketRules(2026, (HealthBracket("I", pln("1"), pln("1")),) * 2, verified=False)
