from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from myinvoices.domain.money import Currency, CurrencyMismatchError, Money

amounts = st.decimals(
    min_value=Decimal("-1000000"), max_value=Decimal("1000000"), places=4, allow_nan=False
)


def pln(value: str) -> Money:
    return Money.of(value, Currency.PLN)


class TestConstruction:
    def test_of_accepts_str_int_and_decimal(self) -> None:
        assert Money.of("1.50", Currency.EUR).amount == Decimal("1.50")
        assert Money.of(2, Currency.EUR).amount == Decimal(2)
        assert Money.of(Decimal("3"), Currency.EUR).amount == Decimal(3)

    def test_float_is_rejected(self) -> None:
        with pytest.raises(TypeError, match="float"):
            Money.of(0.1, Currency.PLN)  # type: ignore[arg-type]

    def test_float_is_rejected_by_constructor(self) -> None:
        with pytest.raises(TypeError, match="Decimal"):
            Money(0.1, Currency.PLN)  # type: ignore[arg-type]

    def test_zero(self) -> None:
        assert Money.zero(Currency.USD).is_zero()
        assert not pln("0.01").is_zero()

    def test_is_immutable(self) -> None:
        money = pln("1")
        with pytest.raises(AttributeError):
            money.amount = Decimal(2)  # type: ignore[misc]


class TestArithmetic:
    def test_add_and_subtract(self) -> None:
        assert pln("1.10") + pln("2.20") == pln("3.30")
        assert pln("5") - pln("7.5") == pln("-2.5")

    def test_negation_and_abs(self) -> None:
        assert -pln("2") == pln("-2")
        assert abs(pln("-2")) == pln("2")

    def test_scalar_multiplication_and_division(self) -> None:
        assert pln("10") * Decimal("0.25") == pln("2.5")
        assert Decimal("3") * pln("2") == pln("6")
        assert pln("10") / 4 == pln("2.5")

    def test_multiplying_money_by_money_is_rejected(self) -> None:
        assert pln("1").__mul__(pln("1")) is NotImplemented

    def test_float_scalar_is_rejected(self) -> None:
        with pytest.raises(TypeError, match="float"):
            pln("1") * 0.5  # type: ignore[operator]

    def test_mixing_currencies_raises(self) -> None:
        with pytest.raises(CurrencyMismatchError):
            pln("1") + Money.of("1", Currency.EUR)
        with pytest.raises(CurrencyMismatchError):
            assert pln("1") < Money.of("1", Currency.EUR)

    def test_non_money_operands_are_not_implemented(self) -> None:
        assert pln("1").__add__(1) is NotImplemented
        assert pln("1").__sub__(1) is NotImplemented
        assert pln("1").__mul__("2") is NotImplemented
        assert pln("1").__mul__(True) is NotImplemented
        assert pln("1").__truediv__(pln("1")) is NotImplemented

    def test_float_divisor_is_rejected(self) -> None:
        with pytest.raises(TypeError, match="float"):
            pln("1") / 0.5  # type: ignore[operator]

    def test_all_comparison_operators(self) -> None:
        assert pln("1") <= pln("1")
        assert pln("2") > pln("1")
        assert not pln("1") > pln("1")

    def test_sum_of_same_currency(self) -> None:
        assert Money.sum([pln("1"), pln("2"), pln("3")], Currency.PLN) == pln("6")
        assert Money.sum([], Currency.PLN) == Money.zero(Currency.PLN)

    def test_ordering(self) -> None:
        assert pln("1") < pln("2")
        assert pln("2") >= pln("2")
        assert max(pln("1"), pln("3")) == pln("3")


class TestRounding:
    def test_round_half_up_to_two_places(self) -> None:
        assert pln("1.005").rounded() == pln("1.01")
        assert pln("-1.005").rounded() == pln("-1.01")
        assert pln("1.004").rounded() == pln("1.00")

    def test_custom_places(self) -> None:
        assert pln("1.23456").rounded(4) == pln("1.2346")


class TestFormatting:
    def test_str_has_amount_and_code(self) -> None:
        assert str(pln("12.3")) == "12.30 PLN"

    def test_repr_round_trips_information(self) -> None:
        assert "PLN" in repr(pln("1"))


class TestProperties:
    @given(amounts, amounts)
    def test_addition_is_commutative(self, a: Decimal, b: Decimal) -> None:
        assert Money(a, Currency.PLN) + Money(b, Currency.PLN) == Money(b, Currency.PLN) + Money(
            a, Currency.PLN
        )

    @given(amounts, amounts, amounts)
    def test_addition_is_associative_exactly(self, a: Decimal, b: Decimal, c: Decimal) -> None:
        ma, mb, mc = (Money(x, Currency.USD) for x in (a, b, c))
        assert (ma + mb) + mc == ma + (mb + mc)

    @given(amounts)
    def test_add_then_subtract_is_identity(self, a: Decimal) -> None:
        m = Money(a, Currency.EUR)
        other = Money(Decimal("123.4567"), Currency.EUR)
        assert (m + other) - other == m

    @given(amounts)
    def test_negation_twice_is_identity(self, a: Decimal) -> None:
        m = Money(a, Currency.EUR)
        negated = -m
        assert -negated == m
