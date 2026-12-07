from datetime import date
from decimal import Decimal

from myinvoices.domain.annual import settle_year
from myinvoices.domain.health_bracket import RULES_2026
from myinvoices.domain.money import Currency, Money


def pln(value: str) -> Money:
    return Money.of(value, Currency.PLN)


def test_tax_return_figures_and_a_health_top_up() -> None:
    result = settle_year(
        2026,
        {Decimal(12): pln("320000.00")},
        social_paid=pln("6000.00"),
        health_paid=pln("9000.00"),
        advances=pln("37000"),
        health_due_monthly=pln("9966.96"),
        brackets=RULES_2026,
    )
    assert result.lines[0].base == pln("309500")
    assert result.tax == pln("37140")
    assert result.balance == pln("140")
    assert result.due == date(2027, 4, 30)
    assert result.health is not None
    assert (result.health.bracket, result.health.balance) == ("III", pln("7973.52"))
    assert result.health.due == date(2027, 5, 20)


def test_social_contributions_can_keep_the_lower_bracket_and_rates_share_deductions() -> None:
    result = settle_year(
        2026,
        {Decimal(12): pln("200000"), Decimal("8.5"): pln("104000")},
        social_paid=pln("5000"),
        health_paid=pln("10000"),
        advances=pln("40000"),
        health_due_monthly=pln("9966.96"),
        brackets=RULES_2026,
    )
    assert result.health is not None
    assert (result.health.bracket, result.health.balance) == ("II", pln("0.00"))
    assert Money.sum((r.deduction for r in result.lines), Currency.PLN) == pln("10000")
    assert result.balance.amount < 0  # overpaid advances


def test_an_empty_year_and_a_year_without_bracket_rules() -> None:
    result = settle_year(2031, {}, pln("0"), pln("0"), pln("0"), pln("0"), None)
    assert (result.tax, result.health, result.lines) == (pln("0"), None, ())
