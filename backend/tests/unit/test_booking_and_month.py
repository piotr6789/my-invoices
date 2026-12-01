from datetime import UTC, datetime
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from myinvoices.domain.booking import (
    BookingError,
    BookingRevision,
    book,
    diff_obligations,
    fingerprint,
    needs_rebooking,
    select_inputs,
    total_payable,
)
from myinvoices.domain.invoice import Invoice
from myinvoices.domain.month import (
    MonthError,
    MonthStatus,
    can_book,
    ensure_can_book,
    ensure_can_complete,
    month_status,
)
from myinvoices.domain.period import Period
from myinvoices.domain.tax import SAMPLE_RULES, LumpSumTaxEngine, ObligationKind
from tests.unit.domain_factories import contractor, cost_invoice, issued_invoice, pln

NOV = Period(2026, 11)
ENGINE = LumpSumTaxEngine(SAMPLE_RULES)
T1 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 3, 9, 0, tzinfo=UTC)


def first_booking() -> BookingRevision:
    return book(NOV, [issued_invoice(NOV)], [cost_invoice(NOV)], ENGINE, [], T1).revision


def test_first_booking_creates_revision_one_with_obligations() -> None:
    result = book(NOV, [issued_invoice(NOV)], [cost_invoice(NOV)], ENGINE, [], T1)
    assert result.created
    assert result.revision.number == 1
    assert result.revision.invoice_numbers == ("1/11/2026",)
    assert result.revision.cost_ids == ("K1",)
    assert result.changes == ()
    assert result.new_cost_ids == ("K1",)
    assert result.revision.obligation(ObligationKind.ZUS).amount == pln("2400")
    assert total_payable(result.revision) == Decimal("2400.00") + Decimal("3014.40") + Decimal(
        "5754.60"
    )


def test_booking_again_with_unchanged_inputs_is_idempotent() -> None:
    rev1 = first_booking()
    again = book(NOV, [issued_invoice(NOV)], [cost_invoice(NOV)], ENGINE, [rev1], T2)
    assert not again.created
    assert again.revision is rev1


def test_a_late_cost_invoice_creates_revision_two_with_a_diff() -> None:
    rev1 = first_booking()
    late = cost_invoice(NOV, ksef="K2", net="400.00", vat="92.00", day=27)
    result = book(NOV, [issued_invoice(NOV)], [cost_invoice(NOV), late], ENGINE, [rev1], T2)
    assert result.created
    assert result.revision.number == 2
    assert result.new_cost_ids == ("K2",)
    changes = {c.kind: c for c in result.changes}
    assert changes[ObligationKind.VAT7].delta == pln("-92")
    assert not changes[ObligationKind.ZUS].changed
    assert not changes[ObligationKind.INCOME_TAX].changed
    assert rev1.cost_ids == ("K1",)  # earlier revisions are never modified


def test_needs_rebooking_only_after_a_booking_and_a_change() -> None:
    invoices = [issued_invoice(NOV)]
    costs = [cost_invoice(NOV)]
    assert not needs_rebooking(NOV, [], invoices, costs)
    rev1 = first_booking()
    assert not needs_rebooking(NOV, [rev1], invoices, costs)
    assert needs_rebooking(NOV, [rev1], invoices, [*costs, cost_invoice(NOV, ksef="K2")])
    assert needs_rebooking(NOV, [rev1], invoices, [cost_invoice(NOV, vat="30.00")])


def test_inputs_from_other_periods_and_drafts_are_ignored() -> None:
    other = Period(2026, 10)
    draft = Invoice(contractor(), NOV.last_day, NOV.last_day, 14, issued_invoice(NOV).lines)
    issued, costs = select_inputs(
        NOV,
        [issued_invoice(NOV), issued_invoice(other), draft],
        [cost_invoice(NOV), cost_invoice(other, ksef="K9")],
    )
    assert len(issued) == 1
    assert [c.ksef_number for c in costs] == ["K1"]


def test_duplicate_cost_invoices_count_once() -> None:
    once = book(NOV, [issued_invoice(NOV)], [cost_invoice(NOV)], ENGINE, [], T1).revision
    twice = book(NOV, [issued_invoice(NOV)], [cost_invoice(NOV)] * 2, ENGINE, [], T1).revision
    assert once.fingerprint == twice.fingerprint
    assert once.obligations == twice.obligations


def test_nothing_to_book_without_issued_invoices() -> None:
    with pytest.raises(BookingError, match="nothing to book"):
        book(NOV, [], [cost_invoice(NOV)], ENGINE, [], T1)


def test_history_must_be_consistent() -> None:
    rev1 = first_booking()
    with pytest.raises(BookingError, match="belongs to"):
        book(Period(2026, 12), [issued_invoice(Period(2026, 12))], [], ENGINE, [rev1], T2)
    with pytest.raises(BookingError, match="without gaps"):
        book(NOV, [issued_invoice(NOV)], [], ENGINE, [rev1, rev1], T2)


def test_revision_validation() -> None:
    rev1 = first_booking()
    with pytest.raises(BookingError, match="timezone-aware"):
        BookingRevision(NOV, 1, datetime(2026, 12, 1), (), (), rev1.obligations, "x")  # noqa: DTZ001
    with pytest.raises(BookingError, match="start at 1"):
        BookingRevision(NOV, 0, T1, (), (), rev1.obligations, "x")


def test_diff_between_identical_revisions_has_no_changes() -> None:
    rev1 = first_booking()
    assert not any(c.changed for c in diff_obligations(rev1, rev1))


def test_month_status_follows_the_ritual() -> None:
    invoices = [issued_invoice(NOV)]
    costs = [cost_invoice(NOV)]
    kwargs = {"invoices": invoices, "costs": costs}
    assert month_status(NOV, completed=False, history=[], **kwargs) is MonthStatus.OPEN
    assert month_status(NOV, completed=True, history=[], **kwargs) is MonthStatus.COMPLETE
    rev1 = first_booking()
    assert month_status(NOV, completed=True, history=[rev1], **kwargs) is MonthStatus.BOOKED
    late = {"invoices": invoices, "costs": [*costs, cost_invoice(NOV, ksef="K2")]}
    assert month_status(NOV, completed=True, history=[rev1], **late) is MonthStatus.NEEDS_REBOOKING


def test_completing_requires_issued_invoices_and_no_drafts() -> None:
    with pytest.raises(MonthError, match="no issued invoices"):
        ensure_can_complete(NOV, [])
    draft = Invoice(contractor(), NOV.last_day, NOV.last_day, 14, issued_invoice(NOV).lines)
    with pytest.raises(MonthError, match="draft"):
        ensure_can_complete(NOV, [issued_invoice(NOV), draft])
    ensure_can_complete(NOV, [issued_invoice(NOV)])


def test_booking_is_locked_until_the_month_is_complete() -> None:
    assert not can_book(MonthStatus.OPEN)
    with pytest.raises(MonthError, match="complete"):
        ensure_can_book(MonthStatus.OPEN)
    for status in (MonthStatus.COMPLETE, MonthStatus.BOOKED, MonthStatus.NEEDS_REBOOKING):
        ensure_can_book(status)


cost_lists = st.lists(
    st.tuples(
        st.decimals(min_value="0", max_value="5000", places=2),
        st.integers(1, 28),
    ),
    max_size=6,
)


def build_costs(items: list[tuple[Decimal, int]]) -> list:  # type: ignore[type-arg]
    return [
        cost_invoice(
            NOV,
            ksef=f"K{i}",
            net=str(net),
            vat=str((net * Decimal("0.23")).quantize(Decimal("0.01"))),
            day=d,
        )
        for i, (net, d) in enumerate(items)
    ]


@given(cost_lists, st.permutations(range(6)))
def test_booking_is_independent_of_input_order(
    items: list[tuple[Decimal, int]], order: list[int]
) -> None:
    costs = build_costs(items)
    shuffled = [costs[i] for i in order if i < len(costs)]
    invoices = [issued_invoice(NOV)]
    assert fingerprint(*select_inputs(NOV, invoices, costs)) == fingerprint(
        *select_inputs(NOV, invoices, shuffled)
    )
    a = book(NOV, invoices, costs, ENGINE, [], T1).revision
    b = book(NOV, invoices, shuffled, ENGINE, [], T1).revision
    assert a.obligations == b.obligations


@given(cost_lists, cost_lists)
def test_rebooking_diff_equals_the_difference_of_independent_results(
    first: list[tuple[Decimal, int]], extra: list[tuple[Decimal, int]]
) -> None:
    invoices = [issued_invoice(NOV)]
    costs_a = build_costs(first)
    costs_b = costs_a + [
        c for c in build_costs(extra) if c.ksef_number not in {x.ksef_number for x in costs_a}
    ]
    rev1 = book(NOV, invoices, costs_a, ENGINE, [], T1).revision
    result = book(NOV, invoices, costs_b, ENGINE, [rev1], T2)
    fresh = book(NOV, invoices, costs_b, ENGINE, [], T2).revision
    assert result.revision.obligations == fresh.obligations
    if result.created:
        for change in result.changes:
            assert (
                change.delta
                == fresh.obligation(change.kind).amount - rev1.obligation(change.kind).amount
            )
    else:
        assert result.revision is rev1
