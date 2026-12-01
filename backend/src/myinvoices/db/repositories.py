"""Repositories: the only place that translates between rows and domain objects."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from myinvoices.db.models import ContractorRow, InvoiceLineRow, InvoiceRow, SellerRow
from myinvoices.domain.contractor import Contractor, Nip
from myinvoices.domain.invoice import Invoice, InvoiceLine, InvoiceStatus, VatMethod
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.domain.seller import SellerProfile
from myinvoices.domain.vat import VatRate

SELLER_ID = 1


class RepositoryError(RuntimeError):
    """A persistence rule was violated (missing record, immutable invoice, ...)."""


@dataclass(frozen=True, slots=True)
class ContractorRecord:
    id: int
    contractor: Contractor


@dataclass(frozen=True, slots=True)
class InvoiceRecord:
    id: int
    contractor_id: int
    invoice: Invoice
    created_at: datetime
    issued_at: datetime | None


@dataclass(frozen=True, slots=True)
class InvoiceFilter:
    period: Period | None = None
    contractor_id: int | None = None
    status: InvoiceStatus | None = None


# ---- seller ------------------------------------------------------------------------------------


def _seller_from_row(row: SellerRow) -> SellerProfile:
    return SellerProfile(
        row.name,
        Nip(row.nip),
        row.address,
        row.phone,
        row.bank_name,
        row.swift,
        row.bank_account,
        row.payment_term_days,
    )


class SellerRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self) -> SellerProfile | None:
        row = self.session.get(SellerRow, SELLER_ID)
        return None if row is None else _seller_from_row(row)

    def save(self, profile: SellerProfile) -> None:
        row = self.session.get(SellerRow, SELLER_ID) or SellerRow(id=SELLER_ID)
        row.name = profile.name
        row.nip = profile.nip.digits
        row.address = profile.address
        row.phone = profile.phone
        row.bank_name = profile.bank_name
        row.swift = profile.swift
        row.bank_account = profile.bank_account
        row.payment_term_days = profile.payment_term_days
        self.session.add(row)
        self.session.flush()


# ---- contractors -------------------------------------------------------------------------------


def _contractor_from_row(row: ContractorRow) -> ContractorRecord:
    return ContractorRecord(row.id, Contractor(row.name, Nip(row.nip), row.address))


class ContractorRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add(self, contractor: Contractor, now: datetime) -> ContractorRecord:
        if self.find_by_nip(contractor.nip) is not None:
            raise RepositoryError(f"a contractor with NIP {contractor.nip} already exists")
        row = ContractorRow(
            name=contractor.name,
            nip=contractor.nip.digits,
            address=contractor.address,
            created_at=now,
        )
        self.session.add(row)
        self.session.flush()
        return _contractor_from_row(row)

    def get(self, contractor_id: int) -> ContractorRecord | None:
        row = self.session.get(ContractorRow, contractor_id)
        return None if row is None else _contractor_from_row(row)

    def find_by_nip(self, nip: Nip) -> ContractorRecord | None:
        row = self.session.scalar(select(ContractorRow).where(ContractorRow.nip == nip.digits))
        return None if row is None else _contractor_from_row(row)

    def all(self) -> list[ContractorRecord]:
        rows = self.session.scalars(select(ContractorRow).order_by(ContractorRow.name))
        return [_contractor_from_row(r) for r in rows]

    def update(self, contractor_id: int, contractor: Contractor) -> ContractorRecord:
        row = self.session.get(ContractorRow, contractor_id)
        if row is None:
            raise RepositoryError(f"no contractor {contractor_id}")
        other = self.find_by_nip(contractor.nip)
        if other is not None and other.id != contractor_id:
            raise RepositoryError(f"a contractor with NIP {contractor.nip} already exists")
        row.name, row.nip, row.address = contractor.name, contractor.nip.digits, contractor.address
        self.session.flush()
        return _contractor_from_row(row)

    def has_invoices(self, contractor_id: int) -> bool:
        found = self.session.scalar(
            select(InvoiceRow.id).where(InvoiceRow.contractor_id == contractor_id).limit(1)
        )
        return found is not None

    def delete(self, contractor_id: int) -> None:
        row = self.session.get(ContractorRow, contractor_id)
        if row is None:
            raise RepositoryError(f"no contractor {contractor_id}")
        if self.has_invoices(contractor_id):
            raise RepositoryError("a contractor with invoices cannot be deleted")
        self.session.delete(row)
        self.session.flush()


# ---- invoices ----------------------------------------------------------------------------------


def _line_from_row(row: InvoiceLineRow) -> InvoiceLine:
    return InvoiceLine(
        row.name,
        row.quantity,
        row.unit,
        Money(row.unit_net, Currency.PLN),
        VatRate(row.vat_label, row.vat_percent),
    )


def _invoice_from_row(row: InvoiceRow) -> InvoiceRecord:
    number = (
        InvoiceNumber(row.number_seq, Period(row.number_year, row.number_month))
        if row.number_seq is not None and row.number_year and row.number_month
        else None
    )
    seller = (
        SellerProfile(
            row.seller_name,
            Nip(row.seller_nip or ""),
            row.seller_address or "",
            row.seller_phone or "",
            row.seller_bank_name or "",
            row.seller_swift or "",
            row.seller_bank_account or "",
            row.payment_term_days,
        )
        if row.seller_name and row.seller_nip and row.seller_bank_account
        else None
    )
    invoice = Invoice(
        Contractor(row.buyer_name, Nip(row.buyer_nip), row.buyer_address),
        row.issue_date,
        row.sale_date,
        row.payment_term_days,
        tuple(_line_from_row(line) for line in row.lines),
        number=number,
        status=InvoiceStatus(row.status),
        ksef_number=row.ksef_number,
        vat_method=VatMethod(row.vat_method),
        seller=seller,
    )
    return InvoiceRecord(row.id, row.contractor_id, invoice, row.created_at, row.issued_at)


def _apply(row: InvoiceRow, invoice: Invoice) -> None:
    row.status = invoice.status.value
    row.issue_date = invoice.issue_date
    row.sale_date = invoice.sale_date
    row.payment_term_days = invoice.payment_term_days
    row.vat_method = invoice.vat_method.value
    row.ksef_number = invoice.ksef_number
    row.number_seq = invoice.number.sequence if invoice.number else None
    row.number_month = invoice.number.period.month if invoice.number else None
    row.number_year = invoice.number.period.year if invoice.number else None
    row.buyer_name = invoice.contractor.name
    row.buyer_nip = invoice.contractor.nip.digits
    row.buyer_address = invoice.contractor.address
    seller = invoice.seller
    row.seller_name = seller.name if seller else None
    row.seller_nip = seller.nip.digits if seller else None
    row.seller_address = seller.address if seller else None
    row.seller_phone = seller.phone if seller else None
    row.seller_bank_name = seller.bank_name if seller else None
    row.seller_swift = seller.swift if seller else None
    row.seller_bank_account = seller.bank_account if seller else None
    row.lines = [
        InvoiceLineRow(
            position=i,
            name=ln.name,
            quantity=ln.quantity,
            unit=ln.unit,
            unit_net=ln.unit_net.amount,
            vat_label=ln.vat_rate.label,
            vat_percent=ln.vat_rate.percent,
        )
        for i, ln in enumerate(invoice.lines)
    ]


class InvoiceRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_draft(self, contractor_id: int, invoice: Invoice, now: datetime) -> InvoiceRecord:
        if invoice.is_issued:
            raise RepositoryError("only drafts can be added; issue an existing draft")
        row = InvoiceRow(contractor_id=contractor_id, created_at=now)
        _apply(row, invoice)
        self.session.add(row)
        self.session.flush()
        return _invoice_from_row(row)

    def get(self, invoice_id: int) -> InvoiceRecord | None:
        row = self.session.get(InvoiceRow, invoice_id)
        return None if row is None else _invoice_from_row(row)

    def update_draft(self, invoice_id: int, invoice: Invoice) -> InvoiceRecord:
        row = self.session.get(InvoiceRow, invoice_id)
        if row is None:
            raise RepositoryError(f"no invoice {invoice_id}")
        if row.status != InvoiceStatus.DRAFT.value:
            raise RepositoryError("an issued invoice is immutable")
        if invoice.is_issued:
            raise RepositoryError("use mark_issued to issue a draft")
        _apply(row, invoice)
        self.session.flush()
        return _invoice_from_row(row)

    def mark_issued(self, invoice_id: int, invoice: Invoice, now: datetime) -> InvoiceRecord:
        row = self.session.get(InvoiceRow, invoice_id)
        if row is None:
            raise RepositoryError(f"no invoice {invoice_id}")
        if row.status != InvoiceStatus.DRAFT.value:
            raise RepositoryError("an issued invoice is immutable")
        if not invoice.is_issued:
            raise RepositoryError("the invoice passed to mark_issued must be issued")
        _apply(row, invoice)
        row.issued_at = now
        self.session.flush()
        return _invoice_from_row(row)

    def delete_draft(self, invoice_id: int) -> None:
        row = self.session.get(InvoiceRow, invoice_id)
        if row is None:
            raise RepositoryError(f"no invoice {invoice_id}")
        if row.status != InvoiceStatus.DRAFT.value:
            raise RepositoryError("only drafts can be deleted")
        self.session.delete(row)
        self.session.flush()

    def search(self, flt: InvoiceFilter | None = None) -> list[InvoiceRecord]:
        flt = flt or InvoiceFilter()
        query = select(InvoiceRow)
        if flt.contractor_id is not None:
            query = query.where(InvoiceRow.contractor_id == flt.contractor_id)
        if flt.status is not None:
            query = query.where(InvoiceRow.status == flt.status.value)
        if flt.period is not None:
            query = query.where(
                InvoiceRow.issue_date >= flt.period.first_day,
                InvoiceRow.issue_date <= flt.period.last_day,
            )
        query = query.order_by(
            InvoiceRow.issue_date.desc(), InvoiceRow.number_seq.desc(), InvoiceRow.id.desc()
        )
        return [_invoice_from_row(r) for r in self.session.scalars(query)]

    def issued_numbers(self) -> list[InvoiceNumber]:
        rows = self.session.scalars(select(InvoiceRow).where(InvoiceRow.number_seq.is_not(None)))
        return [
            InvoiceNumber(r.number_seq, Period(r.number_year, r.number_month))
            for r in rows
            if r.number_seq and r.number_year and r.number_month
        ]

    def latest_for_contractor(self, contractor_id: int) -> InvoiceRecord | None:
        """The most recent invoice of a contractor: the source for "copy last month"."""
        row = self.session.scalar(
            select(InvoiceRow)
            .where(InvoiceRow.contractor_id == contractor_id)
            .order_by(InvoiceRow.issue_date.desc(), InvoiceRow.id.desc())
            .limit(1)
        )
        return None if row is None else _invoice_from_row(row)
