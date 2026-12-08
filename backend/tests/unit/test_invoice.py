from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from myinvoices.domain.contractor import Contractor, Nip
from myinvoices.domain.cost_invoice import CostInvoice, deduplicate
from myinvoices.domain.invoice import (
    DEFAULT_VAT_METHOD,
    Invoice,
    InvoiceError,
    InvoiceLine,
    InvoiceStatus,
    InvoiceTemplate,
    VatMethod,
    compute_totals,
)
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.domain.vat import VAT_8, VAT_23, VatRate


def pln(value: str) -> Money:
    return Money.of(value, Currency.PLN)


def contractor() -> Contractor:
    first_nine = "123456321"
    control = Nip.checksum_digit(first_nine)
    assert control is not None
    return Contractor("Acme Sp. z o.o.", Nip(f"{first_nine}{control}"), "ul. Przykładowa 1")


def line(qty: str, price: str, rate: VatRate = VAT_23, name: str = "Rozwój") -> InvoiceLine:
    return InvoiceLine(name, Decimal(qty), "godz.", pln(price), rate)


def reference_lines() -> tuple[InvoiceLine, ...]:
    return (line("176", "120.00"), line("1", "4000.00", name="Dyżury"))


def draft(lines: tuple[InvoiceLine, ...] | None = None) -> Invoice:
    return Invoice(
        contractor(), date(2026, 10, 30), date(2026, 10, 30), 14, lines or reference_lines()
    )


def test_reference_invoice_totals_match_the_sample() -> None:
    totals = compute_totals(reference_lines())
    assert totals.net == pln("25120.00")
    assert totals.vat == pln("5777.60")
    assert totals.gross == pln("30897.60")
    assert len(totals.by_rate) == 1
    assert totals.by_rate[0].net == pln("25120.00")
    assert totals.by_rate[0].gross == pln("30897.60")


def test_line_amounts_round_half_up_to_the_grosz() -> None:
    item = line("0.333", "10.00")
    assert item.net == pln("3.33")
    assert item.vat == pln("0.77")
    assert item.gross == pln("4.10")


def test_totals_group_by_rate_highest_first() -> None:
    lines = (line("1", "100.00", VAT_8), line("2", "50.00", VAT_23))
    totals = compute_totals(lines)
    assert [s.vat_rate for s in totals.by_rate] == [VAT_23, VAT_8]
    assert totals.vat == pln("23.00") + pln("8.00")


def test_default_method_matches_infakt_sum_of_line_vats() -> None:
    # verified by the owner against inFakt: two lines of 10,10 net at 23% -> net 20,20, VAT 4,64,
    # gross 24,84 (the VAT of every line, 2,32, is summed)
    lines = (line("1", "10.10"), line("1", "10.10"))
    totals = compute_totals(lines)
    assert totals.net == pln("20.20")
    assert totals.vat == pln("4.64")
    assert totals.gross == pln("24.84")
    assert totals.by_rate[0].vat == pln("4.64")
    assert VatMethod.SUM_OF_LINES is DEFAULT_VAT_METHOD


def test_vat_of_tiny_lines_is_summed_line_by_line_by_default() -> None:
    # three lines of 0,10 net at 23%: 0,023 -> 0,02 each; per rate it would be 0,069 -> 0,07
    lines = tuple(line("1", "0.10") for _ in range(3))
    assert sum((ln.vat for ln in lines), pln("0")) == pln("0.06")
    assert compute_totals(lines).vat == pln("0.06")
    assert compute_totals(lines, VatMethod.PER_RATE_SUM).vat == pln("0.07")


def test_the_two_vat_methods_differ_by_a_grosz_on_fractional_line_vat() -> None:
    # two lines of 10,10 net at 23%: each line VAT is 2,323 -> 2,32; the rate total is 4,646 -> 4,65
    lines = (line("1", "10.10"), line("1", "10.10"))
    per_rate = compute_totals(lines, VatMethod.PER_RATE_SUM)
    per_line = compute_totals(lines, VatMethod.SUM_OF_LINES)
    assert per_rate.vat == pln("4.65")
    assert per_line.vat == pln("4.64")
    assert per_rate.net == per_line.net == pln("20.20")
    assert per_rate.gross == pln("24.85")
    assert per_line.gross == pln("24.84")


def test_the_reference_invoice_is_identical_under_both_methods() -> None:
    assert compute_totals(reference_lines(), VatMethod.SUM_OF_LINES) == compute_totals(
        reference_lines(), VatMethod.PER_RATE_SUM
    )


def test_invoice_and_template_carry_the_chosen_vat_method() -> None:
    lines = (line("1", "10.10"), line("1", "10.10"))
    invoice = Invoice(
        contractor(), date(2026, 10, 30), date(2026, 10, 30), 14, lines,
        vat_method=VatMethod.SUM_OF_LINES,
    )  # fmt: skip
    assert invoice.totals.vat == pln("4.64")
    template = InvoiceTemplate.from_invoice(invoice)
    assert template.vat_method is VatMethod.SUM_OF_LINES
    assert template.create_draft(date(2026, 11, 30)).totals.vat == pln("4.64")


def test_empty_invoice_has_zero_totals() -> None:
    totals = compute_totals(())
    assert totals.gross.is_zero()
    assert totals.by_rate == ()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"name": " "}, "name"),
        ({"qty": "-1"}, "positive"),
    ],
)
def test_invalid_lines_are_rejected(kwargs: dict[str, str], message: str) -> None:
    values = {"name": "x", "qty": "1", "price": "1"} | kwargs
    with pytest.raises(ValueError, match=message):
        line(values["qty"], values["price"], name=values["name"])


def test_a_line_may_be_zeroed_by_a_correction() -> None:
    assert line("0", "1").net.is_zero()


def test_line_quantity_must_be_decimal() -> None:
    with pytest.raises(TypeError):
        InvoiceLine("x", 1.5, "szt.", pln("1"), VAT_23)  # type: ignore[arg-type]


def test_issue_locks_the_invoice_and_validates_the_number() -> None:
    invoice = draft()
    issued = invoice.issue(InvoiceNumber(1, Period(2026, 10)))
    assert issued.is_issued
    assert issued.status is InvoiceStatus.ISSUED
    assert str(issued.number) == "1/10/2026"
    with pytest.raises(InvoiceError, match="immutable"):
        issued.with_lines(reference_lines())
    with pytest.raises(InvoiceError, match="immutable"):
        issued.issue(InvoiceNumber(2, Period(2026, 10)))
    with pytest.raises(InvoiceError, match="does not match"):
        invoice.issue(InvoiceNumber(1, Period(2026, 11)))


def test_cannot_issue_without_lines_and_issued_needs_a_number() -> None:
    with pytest.raises(InvoiceError, match="without lines"):
        Invoice(contractor(), date(2026, 10, 30), date(2026, 10, 30), 14, ()).issue(
            InvoiceNumber(1, Period(2026, 10))
        )
    with pytest.raises(ValueError, match="needs a number"):
        Invoice(
            contractor(),
            date(2026, 10, 30),
            date(2026, 10, 30),
            14,
            reference_lines(),
            status=InvoiceStatus.ISSUED,
        )


def test_drafts_can_be_edited_and_dates_follow_the_issue_date() -> None:
    invoice = draft()
    edited = invoice.with_lines((line("10", "100.00"),))
    assert edited.totals.net == pln("1000.00")
    assert invoice.due_date == date(2026, 11, 13)
    assert invoice.period == Period(2026, 10)
    assert invoice.total_in_words.endswith("PLN 60/100")


def test_negative_payment_term_is_rejected() -> None:
    with pytest.raises(ValueError, match="payment term"):
        Invoice(contractor(), date(2026, 10, 30), date(2026, 10, 30), -1, reference_lines())


def test_ksef_number_only_on_issued_invoices() -> None:
    with pytest.raises(InvoiceError, match="issued"):
        draft().with_ksef_number("X")
    issued = draft().issue(InvoiceNumber(1, Period(2026, 10))).with_ksef_number("KSEF-1")
    assert issued.ksef_number == "KSEF-1"


def test_template_creates_next_months_draft_changing_only_hours() -> None:
    issued = draft().issue(InvoiceNumber(1, Period(2026, 10)))
    template = InvoiceTemplate.from_invoice(issued)
    november = template.create_draft(date(2026, 11, 30), quantities={0: Decimal(168)})
    assert november.lines[0].quantity == Decimal(168)
    assert november.lines[1].quantity == Decimal(1)
    assert november.lines[0].unit_net == pln("120.00")
    assert november.payment_term_days == 14
    assert november.number is None
    assert november.sale_date == date(2026, 11, 30)


def test_template_rejects_unknown_line_indexes_and_accepts_a_sale_date() -> None:
    template = InvoiceTemplate.from_invoice(draft())
    with pytest.raises(ValueError, match="no such template lines"):
        template.create_draft(date(2026, 11, 30), quantities={5: Decimal(1)})
    assert template.create_draft(date(2026, 11, 30), sale_date=date(2026, 11, 28)).sale_date == (
        date(2026, 11, 28)
    )


@given(
    st.lists(
        st.tuples(
            st.decimals(min_value="0.01", max_value="500", places=2),
            st.decimals(min_value="0", max_value="9999", places=2),
            st.sampled_from([VAT_8, VAT_23]),
        ),
        min_size=1,
        max_size=8,
    )
)
def test_totals_invariants(items: list[tuple[Decimal, Decimal, VatRate]]) -> None:
    lines = [InvoiceLine("x", q, "szt.", Money(p, Currency.PLN), r) for q, p, r in items]
    totals = compute_totals(lines)
    assert totals.net == Money.sum((ln.net for ln in lines), Currency.PLN)
    assert totals.gross == totals.net + totals.vat
    assert totals.vat == Money.sum((s.vat for s in totals.by_rate), Currency.PLN)
    assert totals.vat.amount >= 0
    assert totals.vat.amount <= totals.net.amount
    # per-rate and per-line VAT can only differ by rounding: at most half a grosz per line
    per_line = Money.sum((ln.vat for ln in lines), Currency.PLN)
    assert abs(totals.vat.amount - per_line.amount) <= Decimal("0.005") * len(lines)


@given(
    st.lists(
        st.tuples(
            st.decimals(min_value="0.01", max_value="500", places=2),
            st.decimals(min_value="0", max_value="9999", places=2),
        ),
        min_size=1,
        max_size=8,
    )
)
def test_sum_of_lines_method_is_exactly_the_sum_of_line_vats(
    items: list[tuple[Decimal, Decimal]],
) -> None:
    lines = [InvoiceLine("x", q, "szt.", Money(p, Currency.PLN), VAT_23) for q, p in items]
    totals = compute_totals(lines, VatMethod.SUM_OF_LINES)
    assert totals.vat == Money.sum((ln.vat for ln in lines), Currency.PLN)
    assert totals.gross == totals.net + totals.vat


@given(st.permutations(range(4)))
def test_totals_do_not_depend_on_line_order(order: list[int]) -> None:
    lines = [line("1", "10.10"), line("2", "3.33", VAT_8), line("3", "7.77"), line("1", "0.99")]
    shuffled = [lines[i] for i in order]
    assert compute_totals(shuffled) == compute_totals(lines)


def cost(ksef: str, day: int = 3) -> CostInvoice:
    return CostInvoice(
        ksef, "Telekom Demo S.A.", "FV/1", date(2026, 11, day), pln("100"), pln("23")
    )


def test_cost_invoice_basics_and_deduplication_by_ksef_number() -> None:
    first = cost("A")
    assert first.gross == pln("123")
    assert first.period == Period(2026, 11)
    unique = deduplicate([first, cost("B"), cost("A", day=9)])
    assert [c.ksef_number for c in unique] == ["A", "B"]
    assert unique[0] is first


def test_cost_invoice_validation() -> None:
    with pytest.raises(ValueError, match="KSeF number"):
        cost(" ")
    with pytest.raises(ValueError, match="currency"):
        CostInvoice("A", "s", "n", date(2026, 11, 1), pln("1"), Money.of("1", Currency.EUR))


def test_a_discount_line_with_a_negative_price_reduces_the_totals() -> None:
    discount = line("1", "-239.00", name="Inne")
    assert discount.net == pln("-239.00")
    assert discount.vat == pln("-54.97")
    totals = compute_totals((line("1", "1000.00"), discount), DEFAULT_VAT_METHOD)
    assert totals.net == pln("761.00")
    assert totals.vat == pln("175.03")
