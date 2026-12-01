"""Purchase (cost) invoices received from KSeF."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from myinvoices.domain.money import Money
from myinvoices.domain.period import Period


@dataclass(frozen=True, slots=True)
class VatGroup:
    """Net and VAT of one VAT rate group of a purchase invoice (``zw`` and ``np`` have VAT 0)."""

    label: str
    net: Money
    vat: Money


@dataclass(frozen=True, slots=True)
class CostInvoice:
    """A purchase invoice. ``ksef_number`` is its identity: fetching twice never duplicates it.

    ``net`` and ``vat`` are the invoice totals (VAT in PLN). ``acquired_on`` is the day KSeF
    assigned the number, which the official docs call the date of receipt and which decides the
    accounting month; without it the issue date is used.
    """

    ksef_number: str
    seller_name: str
    number: str
    issue_date: date
    net: Money
    vat: Money
    acquired_on: date | None = None
    seller_nip: str = ""
    invoice_type: str = "VAT"
    groups: tuple[VatGroup, ...] = ()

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
        """The accounting month: the month of receipt (KSeF number date), else of the issue date."""
        return Period.of(self.acquired_on or self.issue_date)


def deduplicate(costs: list[CostInvoice]) -> list[CostInvoice]:
    """Keep the first invoice per KSeF number, preserving order (idempotent fetching)."""
    seen: set[str] = set()
    unique: list[CostInvoice] = []
    for cost in costs:
        if cost.ksef_number not in seen:
            seen.add(cost.ksef_number)
            unique.append(cost)
    return unique
