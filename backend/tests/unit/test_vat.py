from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from myinvoices.domain.money import Currency, Money
from myinvoices.domain.vat import VAT_0, VAT_23, VatRate


def pln(value: str) -> Money:
    return Money.of(value, Currency.PLN)


def test_vat_23_on_known_net() -> None:
    assert VAT_23.on(pln("25120.00")) == pln("5777.60")


def test_vat_rounds_half_up_to_grosz() -> None:
    assert VatRate.standard(23).on(pln("0.02")) == pln("0.00")
    assert VatRate.standard(23).on(pln("0.03")) == pln("0.01")


def test_zero_rate_gives_zero_vat() -> None:
    assert VAT_0.on(pln("100.00")).is_zero()


@pytest.mark.parametrize("percent", [Decimal(-1), Decimal(101)])
def test_rejects_out_of_range_percent(percent: Decimal) -> None:
    with pytest.raises(ValueError, match="between 0 and 100"):
        VatRate("x", percent)


def test_rejects_non_decimal_percent() -> None:
    with pytest.raises(TypeError):
        VatRate("x", 23.0)  # type: ignore[arg-type]


@given(st.decimals(min_value=0, max_value=10**9, places=2))
def test_vat_is_never_negative_and_not_above_net(net: Decimal) -> None:
    vat = VAT_23.on(Money(net, Currency.PLN))
    assert Decimal(0) <= vat.amount <= net
