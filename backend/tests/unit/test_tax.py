from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.domain.tax import (
    SAMPLE_RULES,
    LumpSumTaxEngine,
    Obligation,
    ObligationKind,
    TaxRules,
    ZusEntry,
    due_date,
    next_business_day,
    zus_entry_for,
)
from tests.unit.domain_factories import cost_invoice, issued_invoice, pln

OCT = Period(2026, 10)
NOV = Period(2026, 11)


def by_kind(obligations: tuple[Obligation, ...]) -> dict[ObligationKind, Obligation]:
    return {o.kind: o for o in obligations}


def test_reference_month_amounts_are_computed_by_hand() -> None:
    # revenue 25 120,00 net, output VAT 5 777,60, one cost with 23,00 VAT, sample rules
    engine = LumpSumTaxEngine(SAMPLE_RULES)
    result = by_kind(engine.compute(OCT, [issued_invoice(OCT)], [cost_invoice(OCT)]))
    assert result[ObligationKind.ZUS].amount == pln("2400")
    assert result[ObligationKind.INCOME_TAX].amount == pln("3014")  # 3 014,40 rounded to full zloty
    assert result[ObligationKind.VAT7].amount == pln("5755")  # 5 777,60 - 23,00 = 5 754,60 rounded


def test_obligations_come_in_a_fixed_order_with_accounts_and_due_dates() -> None:
    accounts = {ObligationKind.ZUS: "ACC-ZUS", ObligationKind.VAT7: "ACC-VAT"}
    engine = LumpSumTaxEngine(SAMPLE_RULES, accounts)
    obligations = engine.compute(OCT, [issued_invoice(OCT)], [])
    assert [o.kind for o in obligations] == [
        ObligationKind.ZUS,
        ObligationKind.INCOME_TAX,
        ObligationKind.VAT7,
    ]
    assert [o.payee_account for o in obligations] == ["ACC-ZUS", None, "ACC-VAT"]
    assert [o.due_date for o in obligations] == [
        date(2026, 11, 20),
        date(2026, 11, 20),
        date(2026, 11, 25),
    ]


def test_due_dates_move_off_weekends() -> None:
    assert due_date(NOV, 20) == date(2026, 12, 21)  # 20 Dec 2026 is a Sunday
    assert due_date(NOV, 25) == date(2026, 12, 25)
    assert next_business_day(date(2026, 12, 19)) == date(2026, 12, 21)
    assert next_business_day(date(2026, 12, 21)) == date(2026, 12, 21)
    assert due_date(Period(2026, 12), 20) == date(2027, 1, 20)


def test_negative_vat_balance_is_an_overpayment_not_a_payment() -> None:
    engine = LumpSumTaxEngine(SAMPLE_RULES)
    big_cost = cost_invoice(OCT, net="50000.00", vat="11500.00")
    vat7 = by_kind(engine.compute(OCT, [issued_invoice(OCT)], [big_cost]))[ObligationKind.VAT7]
    assert vat7.amount.amount < 0
    assert vat7.payable.is_zero()


def test_each_cost_invoice_deducts_its_own_percentage_of_vat() -> None:
    engine = LumpSumTaxEngine(SAMPLE_RULES)
    big = cost_invoice(OCT, ksef="K1", net="2000", vat="1000")
    half = replace(big, deduction_percent=Decimal(50))
    full = cost_invoice(OCT, ksef="K2", net="100", vat="23")
    vat7 = by_kind(engine.compute(OCT, [issued_invoice(OCT)], [half, full]))[ObligationKind.VAT7]
    assert vat7.amount == pln("5255")  # 5 777,60 - 500 - 23 = 5 254,60 -> 5 255


def test_rules_are_validated_and_sample_rules_are_flagged_unverified() -> None:
    assert SAMPLE_RULES.verified is False
    with pytest.raises(ValueError, match="income_tax_rate"):
        TaxRules(Decimal(101), pln("1"))
    with pytest.raises(ValueError, match="income_tax_rate"):
        TaxRules(12.0, pln("1"))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="due days"):
        TaxRules(Decimal(12), pln("1"), vat7_due_day=31)


def test_payable_of_a_positive_amount_is_the_amount() -> None:
    obligation = Obligation(ObligationKind.ZUS, pln("10"), date(2026, 11, 20))
    assert obligation.payable == pln("10")


@given(
    st.decimals(min_value="0", max_value="500000", places=2),
    st.decimals(min_value="0", max_value="30", places=2),
)
def test_income_tax_is_monotonic_in_revenue_and_whole_zloty(
    revenue: Decimal, rate: Decimal
) -> None:
    rules = TaxRules(rate, pln("0"))
    engine = LumpSumTaxEngine(rules)
    invoice = issued_invoice(OCT, hours="1", rate=str(revenue), extra="1")
    bigger = issued_invoice(OCT, hours="1", rate=str(revenue + 100), extra="1")
    low = by_kind(engine.compute(OCT, [invoice], []))[ObligationKind.INCOME_TAX].amount
    high = by_kind(engine.compute(OCT, [bigger], []))[ObligationKind.INCOME_TAX].amount
    assert high.amount >= low.amount
    assert low.amount == low.amount.to_integral_value()


@given(st.lists(st.decimals(min_value="0", max_value="1000", places=2), max_size=6))
def test_vat7_decreases_with_every_additional_cost(vats: list[Decimal]) -> None:
    engine = LumpSumTaxEngine(SAMPLE_RULES)
    invoice = issued_invoice(OCT)
    costs = [cost_invoice(OCT, ksef=f"K{i}", vat=str(v)) for i, v in enumerate(vats)]
    previous: Money | None = None
    for count in range(len(costs) + 1):
        vat7 = by_kind(engine.compute(OCT, [invoice], costs[:count]))[ObligationKind.VAT7].amount
        if previous is not None:
            assert vat7.amount <= previous.amount
        previous = vat7
    assert previous is not None
    assert previous.currency is Currency.PLN


def test_the_owners_october_figures_from_infakt_are_reproduced() -> None:
    """Revenue 31 546,00 net gives 3 785,52, which inFakt shows as 3 786,00 (whole zloty);
    the ZUS contributions are the owner-entered ones with their grosze."""
    from myinvoices.domain.invoice import Invoice, InvoiceLine
    from myinvoices.domain.numbering import InvoiceNumber
    from myinvoices.domain.vat import VAT_23
    from tests.unit.domain_factories import contractor

    def sale(sequence: int, hours: str, price: str) -> Invoice:
        line = InvoiceLine("Usługa", Decimal(hours), "godz.", pln(price), VAT_23)
        draft = Invoice(contractor(), OCT.last_day, OCT.last_day, 14, (line,))
        return draft.issue(InvoiceNumber(sequence, OCT))

    invoices = [sale(1, "176", "120"), sale(2, "63", "102")]  # 21 120,00 + 6 426,00 = 27 546,00
    extra = sale(3, "1", "4000")  # the flat item: 31 546,00 in total
    rules = TaxRules(
        Decimal(12),
        pln("0"),
        zus_schedule=(ZusEntry(Period(2026, 10), pln("420.86"), pln("830.58"), pln("0")),),
    )
    result = by_kind(LumpSumTaxEngine(rules).compute(OCT, [*invoices, extra], []))
    assert result[ObligationKind.INCOME_TAX].amount == pln("3786")
    zus = result[ObligationKind.ZUS]
    assert zus.amount == pln("1251.44")
    assert [p.amount for p in zus.parts] == [pln("420.86"), pln("830.58"), pln("0")]


def test_zus_follows_the_schedule_and_a_new_entry_applies_from_its_month() -> None:
    old = ZusEntry(Period(2026, 1), pln("400"), pln("800"))
    new = ZusEntry(Period(2026, 12), pln("1000"), pln("900"), pln("30"))
    rules = TaxRules(Decimal(12), pln("1"), zus_schedule=(new, old))
    assert zus_entry_for(rules, Period(2025, 12)) is None
    assert zus_entry_for(rules, Period(2026, 11)) == old
    assert zus_entry_for(rules, Period(2026, 12)) == new
    assert zus_entry_for(rules, Period(2027, 3)) == new
    assert new.total == pln("1930")
    engine = LumpSumTaxEngine(rules)
    nov = by_kind(engine.compute(Period(2026, 11), [issued_invoice(Period(2026, 11))], []))
    dec = by_kind(engine.compute(Period(2026, 12), [issued_invoice(Period(2026, 12))], []))
    assert nov[ObligationKind.ZUS].amount == pln("1200")
    assert dec[ObligationKind.ZUS].amount == pln("1930")
    assert LumpSumTaxEngine(rules).compute(
        Period(2025, 12), [issued_invoice(Period(2025, 12))], []
    )[0].amount == pln("1")  # no entry yet: the fallback amount


def test_rounding_can_be_switched_off_per_obligation() -> None:
    rules = TaxRules(Decimal(12), pln("1"), round_income_tax=False, round_vat=False)
    result = by_kind(LumpSumTaxEngine(rules).compute(OCT, [issued_invoice(OCT)], []))
    assert result[ObligationKind.INCOME_TAX].amount == pln("3014.40")
    assert result[ObligationKind.VAT7].amount == pln("5777.60")


def test_cost_deduction_percent_is_validated_and_deducts_to_the_grosz() -> None:
    with pytest.raises(ValueError, match="deduction percent"):
        replace(cost_invoice(OCT), deduction_percent=Decimal(101))
    odd = replace(cost_invoice(OCT, vat="23.01"), deduction_percent=Decimal(50))
    assert odd.deductible_vat == pln("11.51")
