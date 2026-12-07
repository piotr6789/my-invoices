"""What goes into the JPK files, independent of how it is stored."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class Taxpayer:
    """The owner as the tax office knows them (a natural person running a business)."""

    nip: str
    full_name: str  # business name
    tax_office: str  # four-digit code
    first_name: str
    last_name: str
    birth_date: date
    email: str
    voivodeship: str
    county: str
    commune: str
    street: str
    house: str
    flat: str
    city: str
    postal_code: str


@dataclass(frozen=True, slots=True)
class RateAmount:
    percent: Decimal
    label: str
    net: Decimal
    vat: Decimal


@dataclass(frozen=True, slots=True)
class SalesDocument:
    number: str
    issue_date: date
    sale_date: date
    ksef_number: str
    buyer_nip: str
    buyer_name: str
    rates: tuple[RateAmount, ...]  # for a correction: the differences


@dataclass(frozen=True, slots=True)
class PurchaseDocument:
    number: str
    issue_date: date
    ksef_number: str
    seller_nip: str
    seller_name: str
    net: Decimal  # the deductible part
    vat: Decimal
    received: date | None = None


@dataclass(frozen=True, slots=True)
class InvoiceRow:
    name: str
    unit: str
    quantity: Decimal  # negative for the "before" state of a correction
    unit_net: Decimal
    net: Decimal
    rate_label: str


@dataclass(frozen=True, slots=True)
class FullInvoice:
    document: SalesDocument
    seller_name: str
    seller_address: str
    buyer_address: str
    rows: tuple[InvoiceRow, ...]
    corrects: str | None = None
    correction_reason: str | None = None


@dataclass(frozen=True, slots=True)
class LedgerRow:
    entry_date: date
    revenue_date: date
    number: str
    ksef_number: str
    buyer_nip: str
    amount: Decimal
    rate: Decimal
