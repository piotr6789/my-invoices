from decimal import Decimal

import pytest

from myinvoices.domain.money import Currency, Money
from myinvoices.web import prototype_data as proto


def test_year_has_closed_months_up_to_november() -> None:
    year = proto.build_year()
    assert [m.month for m in year] == list(range(1, 12))


def test_every_invoice_and_cost_is_arithmetically_consistent() -> None:
    for month in proto.build_year():
        for invoice in month.invoices:
            assert invoice.gross == invoice.net + invoice.vat
            assert invoice.due > invoice.issued
        for cost in month.costs:
            assert cost.gross == cost.net + cost.vat


@pytest.mark.parametrize("period", ["3M", "6M", "12M"])
def test_dashboard_split_adds_up_to_gross_receipts(period: str) -> None:
    view = proto.build_dashboard(period)
    gross = Money.sum([m.gross_receipts for m in view.months], Currency.PLN)
    assert Money.sum([p.value for p in view.split], Currency.PLN) == gross


def test_dashboard_delta_is_absent_without_a_previous_window() -> None:
    assert proto.build_dashboard("12M").revenue_delta is None
    assert proto.build_dashboard("3M").revenue_delta is not None


def test_month_profit_is_revenue_minus_costs_tax_and_zus() -> None:
    month = proto.build_year()[-1]
    assert month.profit == month.revenue - month.costs_net - month.ryczalt - month.zus
    assert month.ryczalt == (month.revenue * Decimal("0.12")).rounded(2)


def test_obligations_are_due_in_the_following_month() -> None:
    obligations = proto.obligations_for(proto.build_year()[-1])
    assert [o.key for o in obligations] == ["zus", "ryczalt", "vat7"]
    assert all(o.due.month == 12 and o.due.year == 2026 for o in obligations)
    assert all(o.days_left > 0 for o in obligations)
    assert len({o.account for o in obligations}) == 3


def test_late_cost_invoice_lowers_vat7_by_its_vat() -> None:
    data = proto.build_year()[-1]
    late = proto.late_cost_invoice()
    before = proto.obligations_for(data)[2].amount
    after = proto.obligations_for(data, extra_cost=late)[2].amount
    assert before - after == late.vat


def test_stale_month_exposes_previous_and_new_obligations() -> None:
    view = proto.build_month("stale")
    assert view.previous is not None
    assert view.previous[2].amount != view.obligations[2].amount
    assert view.steps[2][2] == "warn"
    assert proto.build_month("open").obligations == []


@pytest.mark.parametrize(
    ("text", "expected"),
    [("1 234,5", "1234.5"), ("1234.5", "1234.5"), ("abc", "0"), ("", "0"), ("-3,25", "-3.25")],
)
def test_parse_decimal_is_lenient(text: str, expected: str) -> None:
    assert proto.parse_decimal(text) == Decimal(expected)


def test_totals_match_the_sample_invoice_from_the_requirements() -> None:
    lines = [
        proto.LineInput("Rozwój", Decimal(176), Decimal(120), "23%"),
        proto.LineInput("Dyżury", Decimal(1), Decimal(4000), "23%"),
    ]
    totals = proto.calculate_totals(lines)
    assert totals.net == Money.of("25120.00", Currency.PLN)
    assert totals.vat == Money.of("5777.60", Currency.PLN)
    assert totals.gross == Money.of("30897.60", Currency.PLN)
    assert len(totals.by_rate) == 1


def test_unknown_vat_label_falls_back_to_the_standard_rate() -> None:
    line = proto.LineInput("x", Decimal(1), Decimal(100), "???")
    assert line.vat == Money.of("23.00", Currency.PLN)


def test_the_prototype_never_embeds_real_looking_data() -> None:
    texts = [i.buyer for i in proto.all_invoices()] + [
        c.seller for c in proto.all_costs(with_late=True)
    ]
    assert all("Demo" in t or t in proto.BUYERS for t in texts)
