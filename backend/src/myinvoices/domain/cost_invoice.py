"""Purchase (cost) invoices received from KSeF."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from myinvoices.domain.money import Money
from myinvoices.domain.period import Period


@dataclass(frozen=True, slots=True)
class CostInvoice:
    """A purchase invoice. ``ksef_number`` is its identity: fetching twice never duplicates it."""

    ksef_number: str
    seller_name: str
    number: str
    issue_date: date
    net: Money
    vat: Money

    def __post_init__(self) -> None:
        if not self.ksef_number.strip():
            raise ValueError("a cost invoice needs a KSeF number")
        if self.net.currency != self.vat.currency:
            raise ValueError("net and VAT must share a currency")

    @property
    def gross(self) -> Money:
        return self.net + self.vat

    @property
    def period(self) -> Period:
        """The accounting month: the month of the issue date (unverified assumption)."""
        return Period.of(self.issue_date)


def deduplicate(costs: list[CostInvoice]) -> list[CostInvoice]:
    """Keep the first invoice per KSeF number, preserving order (idempotent fetching)."""
    seen: set[str] = set()
    unique: list[CostInvoice] = []
    for cost in costs:
        if cost.ksef_number not in seen:
            seen.add(cost.ksef_number)
            unique.append(cost)
    return unique
