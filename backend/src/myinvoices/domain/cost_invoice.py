"""Purchase (cost) invoices received from KSeF."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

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
    deduction_percent: Decimal = Decimal(100)

    def __post_init__(self) -> None:
        if not self.ksef_number.strip():
            raise ValueError("a cost invoice needs a KSeF number")
        if self.net.currency != self.vat.currency:
            raise ValueError("net and VAT must share a currency")
        if not Decimal(0) <= self.deduction_percent <= Decimal(100):
            raise ValueError("deduction percent must be between 0 and 100")

    @property
    def gross(self) -> Money:
        return self.net + self.vat

    @property
    def deductible_vat(self) -> Money:
        """Input VAT that may be deducted: the VAT times the deduction percentage, to the grosz."""
        return (self.vat * self.deduction_percent / Decimal(100)).rounded(2)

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
