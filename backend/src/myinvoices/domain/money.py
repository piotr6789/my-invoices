"""Immutable ``Money`` value object: exact ``Decimal`` amounts with an explicit currency.

Rules (see ADR-0003): floats are rejected, currencies are never mixed implicitly, and
rounding is explicit (``ROUND_HALF_UP``) and only applied when asked for.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

Scalar = Decimal | int


class Currency(StrEnum):
    """Currencies the app handles. Invoices are PLN for now; EUR/USD are reserved for later."""

    PLN = "PLN"
    EUR = "EUR"
    USD = "USD"


class CurrencyMismatchError(ValueError):
    """Raised when an operation mixes two different currencies."""


def _reject_float(value: object) -> None:
    if isinstance(value, float):
        raise TypeError("float is not allowed for money; use Decimal, int or str")


def _as_decimal(value: object) -> Decimal | None:
    """Return ``value`` as Decimal if it is a valid scalar, else None (bool is not a scalar)."""
    _reject_float(value)
    if isinstance(value, bool) or not isinstance(value, Decimal | int):
        return None
    return Decimal(value)


@dataclass(frozen=True, slots=True)
class Money:
    amount: Decimal
    currency: Currency

    def __post_init__(self) -> None:
        if not isinstance(self.amount, Decimal):
            raise TypeError(f"amount must be Decimal, got {type(self.amount).__name__}")

    @classmethod
    def of(cls, amount: Decimal | int | str, currency: Currency) -> Money:
        _reject_float(amount)
        return cls(Decimal(amount), currency)

    @classmethod
    def zero(cls, currency: Currency) -> Money:
        return cls(Decimal(0), currency)

    @classmethod
    def sum(cls, items: Iterable[Money], currency: Currency) -> Money:
        total = cls.zero(currency)
        for item in items:
            total += item
        return total

    def is_zero(self) -> bool:
        return self.amount == 0

    def rounded(self, places: int = 2) -> Money:
        quantum = Decimal(1).scaleb(-places)
        return Money(self.amount.quantize(quantum, rounding=ROUND_HALF_UP), self.currency)

    def _check(self, other: Money) -> None:
        if self.currency != other.currency:
            raise CurrencyMismatchError(f"{self.currency} and {other.currency} cannot be mixed")

    def __add__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._check(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: object) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        self._check(other)
        return Money(self.amount - other.amount, self.currency)

    def __neg__(self) -> Money:
        return Money(-self.amount, self.currency)

    def __abs__(self) -> Money:
        return Money(abs(self.amount), self.currency)

    def __mul__(self, factor: object) -> Money:
        scalar = _as_decimal(factor)
        if scalar is None:
            return NotImplemented
        return Money(self.amount * scalar, self.currency)

    __rmul__ = __mul__

    def __truediv__(self, divisor: object) -> Money:
        scalar = _as_decimal(divisor)
        if scalar is None:
            return NotImplemented
        return Money(self.amount / scalar, self.currency)

    def __lt__(self, other: Money) -> bool:
        self._check(other)
        return self.amount < other.amount

    def __le__(self, other: Money) -> bool:
        self._check(other)
        return self.amount <= other.amount

    def __gt__(self, other: Money) -> bool:
        self._check(other)
        return self.amount > other.amount

    def __ge__(self, other: Money) -> bool:
        self._check(other)
        return self.amount >= other.amount

    def __str__(self) -> str:
        return f"{self.rounded().amount:f} {self.currency.value}"
