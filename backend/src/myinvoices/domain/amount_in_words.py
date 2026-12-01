"""Polish "amount in words" for invoices: ``trzydzieści tysięcy osiemset ... PLN 60/100``."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from myinvoices.domain.money import Money

_UNITS = (
    "",
    "jeden",
    "dwa",
    "trzy",
    "cztery",
    "pięć",
    "sześć",
    "siedem",
    "osiem",
    "dziewięć",
)
_TEENS = (
    "dziesięć",
    "jedenaście",
    "dwanaście",
    "trzynaście",
    "czternaście",
    "piętnaście",
    "szesnaście",
    "siedemnaście",
    "osiemnaście",
    "dziewiętnaście",
)
_TENS = (
    "",
    "",
    "dwadzieścia",
    "trzydzieści",
    "czterdzieści",
    "pięćdziesiąt",
    "sześćdziesiąt",
    "siedemdziesiąt",
    "osiemdziesiąt",
    "dziewięćdziesiąt",
)
_HUNDREDS = (
    "",
    "sto",
    "dwieście",
    "trzysta",
    "czterysta",
    "pięćset",
    "sześćset",
    "siedemset",
    "osiemset",
    "dziewięćset",
)
# (singular, plural for 2-4, plural for 5+) per power of 1000
_SCALES = (
    ("", "", ""),
    ("tysiąc", "tysiące", "tysięcy"),
    ("milion", "miliony", "milionów"),
    ("miliard", "miliardy", "miliardów"),
)


def _below_thousand(n: int) -> list[str]:
    words: list[str] = []
    hundreds, rest = divmod(n, 100)
    if hundreds:
        words.append(_HUNDREDS[hundreds])
    if 10 <= rest < 20:
        words.append(_TEENS[rest - 10])
    else:
        tens, units = divmod(rest, 10)
        if tens:
            words.append(_TENS[tens])
        if units:
            words.append(_UNITS[units])
    return words


def _scale_form(n: int, scale: int) -> str:
    singular, few, many = _SCALES[scale]
    if n == 1:
        return singular
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def integer_in_words(n: int) -> str:
    """A non-negative integer below one trillion in Polish words (``0`` -> ``zero``)."""
    if n < 0 or n >= 1000**4:
        raise ValueError("number out of supported range")
    if n == 0:
        return "zero"
    groups: list[int] = []
    while n:
        n, group = divmod(n, 1000)
        groups.append(group)
    words: list[str] = []
    for scale in range(len(groups) - 1, -1, -1):
        group = groups[scale]
        if group == 0:
            continue
        if scale == 1 and group == 1:
            words.append("tysiąc")  # "tysiąc", never "jeden tysiąc"
            continue
        words.extend(_below_thousand(group))
        if scale:
            words.append(_scale_form(group, scale))
    return " ".join(words)


def amount_in_words(amount: Money) -> str:
    """``30897.60 PLN`` -> ``trzydzieści tysięcy osiemset dziewięćdziesiąt siedem PLN 60/100``."""
    rounded = amount.amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    negative = rounded < 0
    whole, grosze = divmod(int(abs(rounded) * 100), 100)
    text = f"{integer_in_words(whole)} {amount.currency.value} {grosze:02d}/100"
    return f"minus {text}" if negative else text
