from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from myinvoices.domain.money import Currency, Money
from myinvoices.web.formatting import (
    format_date,
    format_datetime,
    format_money,
    format_number,
    format_percent,
    format_signed_money,
    sign_class,
)

NBSP = "\N{NO-BREAK SPACE}"
MINUS = "\N{MINUS SIGN}"


class TestNumber:
    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            ("0", "0,00"),
            ("1234.5", f"1{NBSP}234,50"),
            ("1234567.891", f"1{NBSP}234{NBSP}567,89"),
            ("999.995", f"1{NBSP}000,00"),  # half-up carries into the thousands group
            ("-1234.5", f"{MINUS}1{NBSP}234,50"),
            ("0.005", "0,01"),
            ("-0.004", "0,00"),
        ],
    )
    def test_polish_grouping_and_rounding(self, value: str, expected: str) -> None:
        assert format_number(Decimal(value)) == expected

    def test_places_can_be_changed(self) -> None:
        assert format_number(Decimal("1.23456"), 4) == "1,2346"
        assert format_number(Decimal("12.9"), 0) == "13"

    def test_signed_adds_plus_for_positive_only(self) -> None:
        assert format_number(Decimal("5"), signed=True) == "+5,00"
        assert format_number(Decimal("0"), signed=True) == "0,00"
        assert format_number(Decimal("-5"), signed=True) == f"{MINUS}5,00"

    def test_accepts_int_and_str_but_not_float(self) -> None:
        assert format_number(3) == "3,00"
        assert format_number("3.1") == "3,10"
        with pytest.raises(TypeError, match="float"):
            format_number(1.5)  # type: ignore[arg-type]


class TestMoney:
    def test_money_object(self) -> None:
        assert format_money(Money.of("1234.5", Currency.PLN)) == f"1{NBSP}234,50{NBSP}zł"
        assert format_money(Money.of("2", Currency.EUR)) == f"2,00{NBSP}€"
        assert format_money(Money.of("-3", Currency.USD)) == f"{MINUS}3,00{NBSP}USD"

    def test_bare_number_needs_a_currency(self) -> None:
        assert format_money(Decimal("1"), Currency.USD) == f"1,00{NBSP}USD"
        with pytest.raises(ValueError, match="currency"):
            format_money(Decimal("1"))


class TestPercentAndDate:
    def test_percent(self) -> None:
        assert format_percent(Decimal("10.054")) == "10,05%"
        assert format_percent(Decimal("10.05"), signed=True) == "+10,05%"
        assert format_percent(Decimal("-4.4"), signed=True) == f"{MINUS}4,40%"

    def test_date(self) -> None:
        assert format_date(date(2026, 11, 30)) == "30.11.2026"
        assert format_date(date(2026, 1, 5)) == "05.01.2026"


class TestSignClass:
    def test_gain_loss_flat(self) -> None:
        assert sign_class(Decimal("0.01")) == "gain"
        assert sign_class(Decimal("-0.01")) == "loss"
        assert sign_class(Decimal("0")) == "flat"

    def test_values_that_round_to_zero_are_flat(self) -> None:
        assert sign_class(Decimal("0.004")) == "flat"
        assert sign_class(Decimal("-0.004")) == "flat"


class TestSignedMoney:
    def test_gain_has_a_plus_and_loss_a_minus(self) -> None:
        assert format_signed_money(Money.of("1234", Currency.PLN)) == f"+1{NBSP}234,00{NBSP}zł"
        assert format_signed_money(Money.of("-5", Currency.PLN)) == f"{MINUS}5,00{NBSP}zł"

    def test_zero_and_values_rounding_to_zero_have_no_sign(self) -> None:
        assert format_signed_money(Money.of("0", Currency.PLN)) == f"0,00{NBSP}zł"
        assert format_signed_money(Money.of("0.004", Currency.PLN)) == f"+0,00{NBSP}zł"


def test_stored_utc_moments_are_shown_in_polish_time() -> None:
    assert format_datetime(datetime(2026, 12, 8, 9, 55, tzinfo=UTC)) == "08.12.2026 10:55"
    assert format_datetime(datetime(2026, 7, 8, 9, 55, tzinfo=UTC)) == "08.07.2026 11:55"
    assert format_datetime(datetime(2026, 12, 31, 23, 30, tzinfo=UTC)) == "01.01.2027 00:30"
