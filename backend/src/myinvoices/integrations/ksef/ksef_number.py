"""The KSeF number: ``NIP-YYYYMMDD-12HEX-2HEX`` (35 characters, CRC-8 checksum).

Source: official docs ``faktury/numer-ksef.md`` (verified). The date part is the day KSeF accepted
the invoice, which the docs call the date of receipt of the invoice.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

_PATTERN = re.compile(r"^(\d{10})-(\d{8})-([0-9A-F]{12})-([0-9A-F]{2})$")


def crc8(data: bytes) -> int:
    """CRC-8, polynomial 0x07, initial value 0x00 (no reflection, no final xor)."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


@dataclass(frozen=True, slots=True)
class KsefNumber:
    """A validated KSeF number. Use :meth:`parse`; construction does not re-validate."""

    value: str
    seller_nip: str
    accepted_on: date

    @classmethod
    def parse(cls, text: str, *, verify_checksum: bool = True) -> KsefNumber:
        """Parse a KSeF number; ``verify_checksum=False`` for numbers KSeF itself delivered.

        Some 2025 numbers delivered by KSeF do not satisfy the documented CRC-8, so a received
        number is trusted by its source and only its shape and date are checked.
        """
        match = _PATTERN.match(text.strip())
        if match is None:
            raise ValueError("a KSeF number has 35 characters: NIP-YYYYMMDD-12HEX-2HEX")
        nip, day, _, checksum = match.groups()
        if verify_checksum and f"{crc8(text.strip()[:32].encode()):02X}" != checksum:
            raise ValueError("KSeF number checksum is invalid")
        try:
            accepted_on = date(int(day[:4]), int(day[4:6]), int(day[6:]))
        except ValueError as error:
            raise ValueError("KSeF number contains an invalid date") from error
        return cls(text.strip(), nip, accepted_on)

    @classmethod
    def is_valid(cls, text: str) -> bool:
        try:
            cls.parse(text)
        except ValueError:
            return False
        return True

    def __str__(self) -> str:
        return self.value
