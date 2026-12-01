"""Contractors (buyers) and the Polish tax id (NIP) value type."""

from __future__ import annotations

import re
from dataclasses import dataclass

_WEIGHTS = (6, 5, 7, 2, 3, 4, 5, 6, 7)


@dataclass(frozen=True, slots=True)
class Nip:
    """A valid Polish NIP: 10 digits with a correct checksum, stored without separators."""

    digits: str

    def __post_init__(self) -> None:
        if not re.fullmatch(r"\d{10}", self.digits):
            raise ValueError("NIP must have exactly 10 digits")
        if not self.has_valid_checksum(self.digits):
            raise ValueError("NIP checksum is invalid")

    @staticmethod
    def checksum_digit(first_nine: str) -> int | None:
        """The control digit for the first nine digits, or None when it would be 10 (no NIP)."""
        total = sum(int(d) * w for d, w in zip(first_nine, _WEIGHTS, strict=True))
        control = total % 11
        return None if control == 10 else control

    @classmethod
    def has_valid_checksum(cls, digits: str) -> bool:
        return cls.checksum_digit(digits[:9]) == int(digits[9])

    @classmethod
    def parse(cls, text: str) -> Nip:
        """Accepts dashed, spaced and ``PL``-prefixed spellings of the ten digits."""
        cleaned = re.sub(r"[\s-]", "", text.upper())
        return cls(cleaned.removeprefix("PL"))

    def __str__(self) -> str:
        return self.digits


@dataclass(frozen=True, slots=True)
class Contractor:
    """A company the owner invoices. Entered once, reused every month."""

    name: str
    nip: Nip
    address: str

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("contractor name is required")
        if not self.address.strip():
            raise ValueError("contractor address is required")
