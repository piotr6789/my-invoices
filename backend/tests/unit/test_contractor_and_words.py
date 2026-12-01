from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from myinvoices.domain.amount_in_words import amount_in_words, integer_in_words
from myinvoices.domain.contractor import Contractor, Nip
from myinvoices.domain.money import Currency, Money


def make_nip(first_nine: str) -> str:
    control = Nip.checksum_digit(first_nine)
    assert control is not None
    return f"{first_nine}{control}"


def test_nip_with_valid_checksum_is_accepted_in_common_spellings() -> None:
    digits = make_nip("123456321")
    assert Nip(digits).digits == digits
    dashed = f"{digits[:3]}-{digits[3:6]}-{digits[6:8]}-{digits[8:]}"
    assert Nip.parse(dashed) == Nip(digits)
    assert Nip.parse(f"PL {digits}") == Nip(digits)
    assert str(Nip(digits)) == digits


@pytest.mark.parametrize("text", ["123", "12345632a8", "12345632180", ""])
def test_malformed_nips_are_rejected(text: str) -> None:
    with pytest.raises(ValueError, match="NIP"):
        Nip.parse(text)


def test_wrong_checksum_is_rejected() -> None:
    good = make_nip("123456321")
    bad = good[:9] + str((int(good[9]) + 1) % 10)
    with pytest.raises(ValueError, match="checksum"):
        Nip(bad)


def test_prefixes_with_checksum_ten_are_not_nips() -> None:
    # first nine digits that give a control value of 10 can never form a NIP
    found = [n for n in (f"{i:09d}" for i in range(200)) if Nip.checksum_digit(n) is None]
    assert found


@given(st.integers(100_000_000, 999_999_999))
def test_generated_nips_round_trip(prefix: int) -> None:
    first_nine = str(prefix)
    if Nip.checksum_digit(first_nine) is None:
        return
    nip = Nip(make_nip(first_nine))
    assert Nip.parse(str(nip)) == nip


def test_contractor_requires_name_and_address() -> None:
    nip = Nip(make_nip("123456321"))
    assert Contractor("Acme Sp. z o.o.", nip, "ul. Przykładowa 1, 00-000 Miasto").name
    with pytest.raises(ValueError, match="name"):
        Contractor(" ", nip, "x")
    with pytest.raises(ValueError, match="address"):
        Contractor("Acme", nip, " ")


@pytest.mark.parametrize(
    ("number", "words"),
    [
        (0, "zero"),
        (1, "jeden"),
        (12, "dwanaście"),
        (21, "dwadzieścia jeden"),
        (100, "sto"),
        (215, "dwieście piętnaście"),
        (1000, "tysiąc"),
        (2000, "dwa tysiące"),
        (5000, "pięć tysięcy"),
        (12000, "dwanaście tysięcy"),
        (22000, "dwadzieścia dwa tysiące"),
        (112000, "sto dwanaście tysięcy"),
        (1_000_000, "jeden milion"),
        (2_300_000, "dwa miliony trzysta tysięcy"),
        (5_000_000, "pięć milionów"),
        (1_000_001_000, "jeden miliard tysiąc"),
    ],
)
def test_integer_in_words(number: int, words: str) -> None:
    assert integer_in_words(number) == words


def test_integer_in_words_rejects_out_of_range() -> None:
    with pytest.raises(ValueError, match="range"):
        integer_in_words(-1)
    with pytest.raises(ValueError, match="range"):
        integer_in_words(1000**4)


def test_amount_in_words_matches_the_reference_invoice() -> None:
    amount = Money.of("30897.60", Currency.PLN)
    assert amount_in_words(amount) == (
        "trzydzieści tysięcy osiemset dziewięćdziesiąt siedem PLN 60/100"
    )


def test_amount_in_words_rounds_to_grosz_and_handles_zero_and_negative() -> None:
    assert amount_in_words(Money.of("0.005", Currency.PLN)) == "zero PLN 01/100"
    assert amount_in_words(Money.of("100", Currency.PLN)) == "sto PLN 00/100"
    assert amount_in_words(Money(Decimal("-1.50"), Currency.PLN)) == "minus jeden PLN 50/100"


@given(st.integers(0, 10**9))
def test_every_supported_integer_has_words(number: int) -> None:
    assert integer_in_words(number).strip() != ""
