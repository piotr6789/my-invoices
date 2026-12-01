"""Invoice numbers in the ``n/MM/YYYY`` scheme: n-th invoice of a month.

Assumption (unverified, see docs/03-calculations.md): the sequence restarts every month.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from myinvoices.domain.period import Period

_PATTERN = re.compile(r"^(\d{1,6})/(\d{2})/(\d{4})$")


@dataclass(frozen=True, slots=True)
class InvoiceNumber:
    sequence: int
    period: Period

    def __post_init__(self) -> None:
        if self.sequence < 1:
            raise ValueError("invoice sequence starts at 1")

    @classmethod
    def parse(cls, text: str) -> InvoiceNumber:
        match = _PATTERN.match(text.strip())
        if match is None:
            raise ValueError(f"not an invoice number of the form n/MM/YYYY: {text!r}")
        return cls(int(match.group(1)), Period(int(match.group(3)), int(match.group(2))))

    @property
    def sort_key(self) -> tuple[int, int, int]:
        return (self.period.year, self.period.month, self.sequence)

    def __str__(self) -> str:
        return f"{self.sequence}/{self.period.month:02d}/{self.period.year}"


def next_number(existing: Iterable[InvoiceNumber], period: Period) -> InvoiceNumber:
    """The number after the highest one already used in ``period`` (1 for an empty month)."""
    used = [n.sequence for n in existing if n.period == period]
    return InvoiceNumber(max(used, default=0) + 1, period)


def find_gaps(existing: Iterable[InvoiceNumber], period: Period) -> list[int]:
    """Missing sequence numbers below the highest used one in ``period``."""
    used = {n.sequence for n in existing if n.period == period}
    if not used:
        return []
    return [i for i in range(1, max(used)) if i not in used]


def find_duplicates(existing: Iterable[InvoiceNumber]) -> list[InvoiceNumber]:
    counts = Counter(existing)
    return sorted((n for n, c in counts.items() if c > 1), key=lambda n: n.sort_key)
