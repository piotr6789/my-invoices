"""Lump-sum income tax computed the way inFakt's monthly statement does it.

The figures are synthetic; the rules were read off real inFakt statements (docs/03-calculations.md):
per-line rates, social contributions deducted in full and half of the health contribution, the base
of every rate rounded to whole zloty (half up), the sum of the taxes rounded to whole zloty.
"""

from datetime import date
from decimal import Decimal

from myinvoices.domain.invoice import Invoice, InvoiceLine
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.domain.tax import (
    SAMPLE_RULES,
    ContributionPayment,
    LumpSumTaxEngine,
    ObligationKind,
    TaxRules,
    ZusEntry,
)
from myinvoices.domain.vat import VatRate
from tests.unit.domain_factories import contractor, pln

PERIOD = Period(2026, 6)
VAT_23 = VatRate("23%", Decimal(23))


def invoice(*lines: InvoiceLine, sequence: int = 1) -> Invoice:
    day = date(2026, 6, 30)
    return Invoice(contractor(), day, day, 14, tuple(lines)).issue(InvoiceNumber(sequence, PERIOD))


def line(net: str, rate: str | None = None) -> InvoiceLine:
    return InvoiceLine(
        "Usługa", Decimal(1), "szt.", pln(net), VAT_23, Decimal(rate) if rate else None
    )


def rules(**kwargs: object) -> TaxRules:
    return TaxRules(
        income_tax_rate=Decimal(12),
        zus_monthly=pln("0"),
        zus_schedule=(ZusEntry(Period(2026, 1), pln("400.60"), pln("800.50"), pln("0")),),
        **kwargs,  # type: ignore[arg-type]
    )


def income_tax(engine_rules: TaxRules, *invoices: Invoice) -> tuple[Decimal, list[str]]:
    result = LumpSumTaxEngine(engine_rules).compute(PERIOD, invoices, [])
    obligation = next(o for o in result if o.kind is ObligationKind.INCOME_TAX)
    return obligation.amount.amount, [str(p.amount.amount) for p in obligation.parts]


def test_contributions_reduce_the_base_which_is_rounded_before_the_rate() -> None:
    # 10 000,00 - 400,60 - 50% of 800,50 (400,25) = 9 199,15 -> base 9 199
    # 12% = 1 103,88 -> 1 104
    tax, parts = income_tax(rules(), invoice(line("10000.00")))
    assert tax == Decimal(1104)
    assert parts == ["1103.88"]


def test_base_rounds_half_up_to_whole_zloty() -> None:
    # 10 000,50 - 400,60 - 400,25 = 9 199,65 -> 9 200 (not 9 199)
    _, parts = income_tax(rules(), invoice(line("10000.50")))
    assert parts == ["1104.00"]


def test_every_line_can_have_its_own_rate() -> None:
    # 8 000 at 12% and 2 000 at 8,5%; contributions split by revenue share 80/20
    tax, parts = income_tax(rules(), invoice(line("8000.00"), line("2000.00", "8.5")))
    # social: 320,48 / 80,12; health(50%): 320,20 / 80,05
    # 12%: 8000 - 320,48 - 320,20 = 7359,32 -> 7359 -> 883,08
    # 8,5%: 2000 - 80,12 - 80,05 = 1839,83 -> 1840 -> 156,40
    assert parts == ["883.08", "156.40"]
    assert tax == Decimal(1039)  # 1 039,48


def test_without_a_zus_schedule_nothing_is_deducted() -> None:
    plain = TaxRules(income_tax_rate=Decimal(12), zus_monthly=pln("0"))
    tax, _ = income_tax(plain, invoice(line("10000.00")))
    assert tax == Decimal(1200)


def test_deduction_can_be_switched_off() -> None:
    tax, _ = income_tax(rules(deduct_previous_month_zus=False), invoice(line("10000.00")))
    assert tax == Decimal(1200)


def test_contributions_larger_than_revenue_never_make_the_tax_negative() -> None:
    tax, _ = income_tax(rules(), invoice(line("100.00")))
    assert tax == Decimal(0)


def test_sample_rules_still_apply_the_rate_without_deductions() -> None:
    result = LumpSumTaxEngine(SAMPLE_RULES).compute(PERIOD, [invoice(line("1000.00"))], [])
    assert next(o for o in result if o.kind is ObligationKind.INCOME_TAX).amount == pln("120")


def payment(day: str, social: str, health: str) -> ContributionPayment:
    return ContributionPayment(date.fromisoformat(day), pln(social), pln(health), pln("0"))


def test_payments_made_in_the_month_replace_the_schedule() -> None:
    # social 500,00 + 50% of 1 000,00 health = 1 000,00 -> base 9 000 -> 1 080
    paid = rules(contributions_paid=(payment("2026-06-12", "500.00", "1000.00"),))
    tax, _ = income_tax(paid, invoice(line("10000.00")))
    assert tax == Decimal(1080)


def test_an_annual_health_settlement_is_just_a_larger_health_payment() -> None:
    paid = rules(contributions_paid=(payment("2026-06-20", "420.86", "1332.98"),))
    # 10 000 - 420,86 - 666,49 = 8 912,65 -> 8 913 -> 1 069,56 -> 1 070
    tax, _ = income_tax(paid, invoice(line("10000.00")))
    assert tax == Decimal(1070)


def test_several_payments_in_one_month_add_up() -> None:
    paid = rules(
        contributions_paid=(
            payment("2026-06-02", "400.00", "0"),
            payment("2026-06-28", "0", "800.00"),
        )
    )
    tax, _ = income_tax(paid, invoice(line("10000.00")))
    assert tax == Decimal(1104)  # (10 000 - 400 - 400) * 12%


def test_payments_in_other_months_do_not_count_and_the_schedule_applies() -> None:
    other = rules(contributions_paid=(payment("2026-05-20", "999.00", "999.00"),))
    tax, _ = income_tax(other, invoice(line("10000.00")))
    assert tax == Decimal(1104)  # the schedule of the previous month, as without any payment
