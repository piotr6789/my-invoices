from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from myinvoices.domain.numbering import (
    InvoiceNumber,
    find_duplicates,
    find_gaps,
    next_number,
)
from myinvoices.domain.period import Period

OCT = Period(2026, 10)


def test_period_arithmetic_crosses_year_boundaries() -> None:
    assert Period(2026, 12).next == Period(2027, 1)
    assert Period(2026, 1).previous == Period(2025, 12)
    assert Period(2026, 11).add_months(-11) == Period(2025, 12)
    assert Period(2026, 11).add_months(14) == Period(2028, 1)


def test_period_basics() -> None:
    period = Period.of(date(2026, 2, 17))
    assert period == Period(2026, 2)
    assert period.first_day == date(2026, 2, 1)
    assert period.last_day == date(2026, 2, 28)
    assert Period(2028, 2).last_day == date(2028, 2, 29)
    assert period.contains(date(2026, 2, 28))
    assert not period.contains(date(2026, 3, 1))
    assert str(period) == "2026-02"
    assert period.label_pl == "luty 2026"
    assert Period.parse("2026-11") == Period(2026, 11)


def test_periods_sort_chronologically() -> None:
    assert sorted([Period(2027, 1), Period(2026, 12), Period(2026, 3)]) == [
        Period(2026, 3),
        Period(2026, 12),
        Period(2027, 1),
    ]


@pytest.mark.parametrize("text", ["2026", "2026-", "x-1", "2026-13", "1800-01"])
def test_invalid_periods_are_rejected(text: str) -> None:
    with pytest.raises(ValueError, match=r"YYYY-MM|month|year"):
        Period.parse(text)


@given(st.integers(2000, 2100), st.integers(1, 12), st.integers(-600, 600))
def test_add_months_round_trips(year: int, month: int, delta: int) -> None:
    period = Period(year, month)
    assert period.add_months(delta).add_months(-delta) == period


def test_number_formats_and_parses() -> None:
    number = InvoiceNumber(1, OCT)
    assert str(number) == "1/10/2026"
    assert InvoiceNumber.parse("1/10/2026") == number
    assert InvoiceNumber.parse(" 12/01/2027 ") == InvoiceNumber(12, Period(2027, 1))


@pytest.mark.parametrize("text", ["1/2026", "a/10/2026", "1/13/2026", "1-10-2026", ""])
def test_invalid_numbers_are_rejected(text: str) -> None:
    with pytest.raises(ValueError, match=r"invoice number|month"):
        InvoiceNumber.parse(text)


def test_sequence_must_start_at_one() -> None:
    with pytest.raises(ValueError, match="starts at 1"):
        InvoiceNumber(0, OCT)


def test_next_number_restarts_every_month() -> None:
    used = [InvoiceNumber(1, OCT), InvoiceNumber(2, OCT), InvoiceNumber(7, Period(2026, 9))]
    assert next_number(used, OCT) == InvoiceNumber(3, OCT)
    assert next_number(used, Period(2026, 11)) == InvoiceNumber(1, Period(2026, 11))
    assert next_number([], OCT) == InvoiceNumber(1, OCT)


def test_gaps_and_duplicates_are_detected() -> None:
    used = [InvoiceNumber(1, OCT), InvoiceNumber(4, OCT), InvoiceNumber(4, OCT)]
    assert find_gaps(used, OCT) == [2, 3]
    assert find_gaps([], OCT) == []
    assert find_duplicates(used) == [InvoiceNumber(4, OCT)]
    assert find_duplicates([InvoiceNumber(1, OCT)]) == []


@given(st.sets(st.integers(1, 50), min_size=1, max_size=20))
def test_next_number_never_collides_and_gaps_are_below_the_max(sequences: set[int]) -> None:
    used = [InvoiceNumber(s, OCT) for s in sequences]
    assert next_number(used, OCT) not in used
    assert all(gap < max(sequences) for gap in find_gaps(used, OCT))
