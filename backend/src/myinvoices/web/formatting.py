"""Polish (pl-PL) presentation formatting for numbers, money, percentages and dates.

Presentation layer only: values stay ``Decimal`` all the way, rounding is ROUND_HALF_UP, and
floats are rejected. Thousands are separated by a non-breaking space so figures never wrap.
"""

from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from myinvoices.domain.money import Currency, Money
from myinvoices.localtime import to_local

NBSP = "\N{NO-BREAK SPACE}"
MINUS = "\N{MINUS SIGN}"  # typographic minus, same width as a plus sign

_CURRENCY_SUFFIX = {
    Currency.PLN: "zł",
    Currency.EUR: "€",
    Currency.USD: "USD",
}


def _decimal(value: Decimal | int | str) -> Decimal:
    if isinstance(value, float):
        raise TypeError("float is not allowed for formatting; use Decimal")
    return Decimal(value)


def _quantize(value: Decimal, places: int) -> Decimal:
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def format_number(value: Decimal | int | str, places: int = 2, *, signed: bool = False) -> str:
    """``1234.5`` -> ``1 234,50``. With ``signed`` a plus/minus sign is always shown."""
    rounded = _quantize(_decimal(value), places)
    negative = rounded < 0
    integer, _, fraction = f"{abs(rounded):f}".partition(".")
    groups = f"{int(integer):,}".replace(",", NBSP)
    text = groups + ("," + fraction if fraction else "")
    if negative:
        return MINUS + text
    return ("+" + text) if signed and rounded > 0 else text


def format_money(value: Money | Decimal | int | str, currency: Currency | None = None) -> str:
    """``Money(1234.5, PLN)`` -> ``1 234,50 zł``."""
    if isinstance(value, Money):
        amount, cur = value.amount, value.currency
    else:
        if currency is None:
            raise ValueError("currency is required for a bare number")
        amount, cur = _decimal(value), currency
    return f"{format_number(amount)}{NBSP}{_CURRENCY_SUFFIX[cur]}"


def format_signed_money(value: Money) -> str:
    """Like :func:`format_money` but with an explicit plus for gains (losses keep the minus)."""
    text = format_money(value)
    return "+" + text if value.amount > 0 and not text.startswith(MINUS) else text


def format_percent(value: Decimal | int | str, places: int = 2, *, signed: bool = False) -> str:
    """Percentage points: ``10.05`` -> ``10,05%``; with ``signed`` -> ``+10,05%``."""
    return format_number(value, places, signed=signed) + "%"


def format_date(value: date) -> str:
    return f"{value.day:02d}.{value.month:02d}.{value.year}"


def format_datetime(value: datetime) -> str:
    """A stored (UTC) moment as Polish date and time."""
    local = to_local(value)
    return f"{format_date(local)} {local:%H:%M}"


def badge_tone(ticker: str) -> int:
    """Stable chart-series tone (1-6) for a ticker badge, derived from its characters."""
    return sum(ord(char) for char in ticker.upper()) % 6 + 1


def sign_class(value: Decimal | int | str) -> str:
    """CSS modifier for a result: ``gain``, ``loss`` or ``flat`` (after rounding to 2 places)."""
    rounded = _quantize(_decimal(value), 2)
    if rounded > 0:
        return "gain"
    return "loss" if rounded < 0 else "flat"
