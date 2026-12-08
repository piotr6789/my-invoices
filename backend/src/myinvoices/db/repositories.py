"""Repositories: the only place that translates between rows and domain objects."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session, selectinload

from myinvoices.db.models import (
    ContractorRow,
    CostInvoiceRow,
    InvoiceLineRow,
    InvoiceRow,
    SellerRow,
    SyncRunRow,
    SyncStateRow,
)
from myinvoices.domain.contractor import Contractor, Nip
from myinvoices.domain.cost_invoice import CostInvoice, VatGroup
from myinvoices.domain.invoice import (
    Correction,
    Invoice,
    InvoiceLine,
    InvoiceStatus,
    VatMethod,
)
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
class KsefState:
    """Where an issued invoice stands in KSeF: none, pending, accepted, rejected or imported.

    ``imported`` marks a historical invoice brought in from another system: it counts in the
    month and the reports but is never sent to KSeF.
    """

    state: str = "none"
    reference: str | None = None
    error: str | None = None
    sent_at: datetime | None = None
    has_xml: bool = False


@dataclass(frozen=True, slots=True)
class InvoiceRecord:
    id: int
    contractor_id: int
    invoice: Invoice
    created_at: datetime
    issued_at: datetime | None
    ksef: KsefState = field(default_factory=KsefState)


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
        row.income_tax_rate,
    )


def _invoice_from_row(row: InvoiceRow) -> InvoiceRecord:
    number = (
        InvoiceNumber(
            row.number_seq, Period(row.number_year, row.number_month), row.number_kind == "KOR"
        )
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
        tuple(_line_from_row(line) for line in row.lines if not line.before),
        number=number,
        status=InvoiceStatus(row.status),
        ksef_number=row.ksef_number,
        vat_method=VatMethod(row.vat_method),
        seller=seller,
        correction=_correction_from_row(row),
    )
    ksef = KsefState(
        row.ksef_state,
        row.ksef_reference,
        row.ksef_error,
        row.ksef_sent_at,
        row.ksef_xml is not None,
    )
    return InvoiceRecord(row.id, row.contractor_id, invoice, row.created_at, row.issued_at, ksef)


def _correction_from_row(row: InvoiceRow) -> Correction | None:
    original = row.corrects
    if original is None or not row.correction_year or not row.correction_month:
        return None
    number = InvoiceNumber(
        original.number_seq or 1,
        Period(original.number_year or 1, original.number_month or 1),
    )
    return Correction(
        str(number),
        original.issue_date,
        original.ksef_number,
        row.correction_reason or "",
        tuple(_line_from_row(line) for line in row.lines if line.before),
        Period(row.correction_year, row.correction_month),
    )


def _line_row(position: int, ln: InvoiceLine, *, before: bool) -> InvoiceLineRow:
    return InvoiceLineRow(
        position=position,
        name=ln.name,
        quantity=ln.quantity,
        unit=ln.unit,
        unit_net=ln.unit_net.amount,
        vat_label=ln.vat_rate.label,
        vat_percent=ln.vat_rate.percent,
        income_tax_rate=ln.income_tax_rate,
        before=before,
    )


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
    row.number_kind = "KOR" if invoice.number and invoice.number.correction else ""
    correction = invoice.correction
    row.correction_reason = correction.reason if correction else None
    row.correction_year = correction.accounting.year if correction else None
    row.correction_month = correction.accounting.month if correction else None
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
    before = correction.before if correction else ()
    row.lines = [_line_row(i, ln, before=False) for i, ln in enumerate(invoice.lines)]
    row.lines += [_line_row(i, ln, before=True) for i, ln in enumerate(before)]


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

    def add_correction_draft(
        self, original_id: int, contractor_id: int, invoice: Invoice, now: datetime
    ) -> InvoiceRecord:
        original = self.session.get(InvoiceRow, original_id)
        if original is None:
            raise RepositoryError(f"no invoice {original_id}")
        row = InvoiceRow(contractor_id=contractor_id, created_at=now, corrects=original)
        _apply(row, invoice)
        self.session.add(row)
        self.session.flush()
        return _invoice_from_row(row)

    def corrections_of(self, original_id: int) -> list[InvoiceRecord]:
        """Corrections of an invoice, oldest first."""
        query = select(InvoiceRow).where(InvoiceRow.corrects_id == original_id)
        return [_invoice_from_row(r) for r in self.session.scalars(query.order_by(InvoiceRow.id))]

    def original_id(self, invoice_id: int) -> int | None:
        row = self.session.get(InvoiceRow, invoice_id)
        return None if row is None else row.corrects_id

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
        row.ksef_state = "none"  # a reopened draft may carry the "renumber" mark
        self.session.flush()
        return _invoice_from_row(row)

    def reopen(self, invoice_id: int, *, renumber: bool) -> InvoiceRecord:
        """Turn an invoice KSeF does not have (never sent, or refused) back into a draft. It keeps
        its number, which stays reserved; ``renumber`` makes the next issue take a following one."""
        row = self.session.get(InvoiceRow, invoice_id)
        if row is None:
            raise RepositoryError(f"no invoice {invoice_id}")
        if row.status != InvoiceStatus.ISSUED.value or row.ksef_state not in ("none", "rejected"):
            raise RepositoryError("an invoice that KSeF may have is immutable")
        row.status = InvoiceStatus.DRAFT.value
        row.issued_at = None
        row.ksef_state = "renumber" if renumber else "none"
        row.ksef_reference = None
        row.ksef_error = None
        row.ksef_sent_at = None
        row.ksef_xml = None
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
        return self._records(query)

    def accounted_in(self, period: Period) -> list[InvoiceRecord]:
        """Invoices of one accounting month (drafts included), newest first."""
        query = (
            select(InvoiceRow)
            .where(
                or_(
                    InvoiceRow.sale_date.between(period.first_day, period.last_day),
                    InvoiceRow.issue_date.between(period.first_day, period.last_day),
                    and_(
                        InvoiceRow.correction_year == period.year,
                        InvoiceRow.correction_month == period.month,
                    ),
                )
            )
            .order_by(
                InvoiceRow.issue_date.desc(), InvoiceRow.number_seq.desc(), InvoiceRow.id.desc()
            )
        )
        return [r for r in self._records(query) if r.invoice.period == period]

    def _records(self, query: Select[InvoiceRow]) -> list[InvoiceRecord]:
        query = query.options(selectinload(InvoiceRow.lines), selectinload(InvoiceRow.corrects))
        return [_invoice_from_row(r) for r in self.session.scalars(query)]

    def issued_numbers(self) -> list[InvoiceNumber]:
        rows = self.session.scalars(select(InvoiceRow).where(InvoiceRow.number_seq.is_not(None)))
        return [
            InvoiceNumber(
                r.number_seq, Period(r.number_year, r.number_month), r.number_kind == "KOR"
            )
            for r in rows
            if r.number_seq and r.number_year and r.number_month
        ]

    def set_ksef_state(
        self,
        invoice_id: int,
        *,
        state: str,
        reference: str | None = None,
        error: str | None = None,
        sent_at: datetime | None = None,
        ksef_number: str | None = None,
        xml: bytes | None = None,
    ) -> InvoiceRecord:
        """Record the KSeF submission progress of an issued invoice (never touches its content)."""
        row = self.session.get(InvoiceRow, invoice_id)
        if row is None:
            raise RepositoryError(f"no invoice {invoice_id}")
        if row.status != InvoiceStatus.ISSUED.value:
            raise RepositoryError("only an issued invoice can be sent to KSeF")
        row.ksef_state = state
        row.ksef_error = error
        if reference is not None:
            row.ksef_reference = reference
        if sent_at is not None:
            row.ksef_sent_at = sent_at
        if ksef_number is not None:
            row.ksef_number = ksef_number
        if xml is not None:
            row.ksef_xml = xml
        self.session.flush()
        return _invoice_from_row(row)

    def ksef_xml(self, invoice_id: int) -> bytes | None:
        row = self.session.get(InvoiceRow, invoice_id)
        return None if row is None else row.ksef_xml

    def ksef_upo(self, invoice_id: int) -> bytes | None:
        row = self.session.get(InvoiceRow, invoice_id)
        return None if row is None else row.ksef_upo

    def set_ksef_upo(self, invoice_id: int, upo: bytes) -> None:
        row = self.session.get(InvoiceRow, invoice_id)
        if row is None:
            raise RepositoryError(f"no invoice {invoice_id}")
        row.ksef_upo = upo
        self.session.flush()

    def latest_for_contractor(self, contractor_id: int) -> InvoiceRecord | None:
        """The most recent invoice of a contractor: the source for "copy last month"."""
        row = self.session.scalar(
            select(InvoiceRow)
            .where(InvoiceRow.contractor_id == contractor_id, InvoiceRow.corrects_id.is_(None))
            .order_by(InvoiceRow.issue_date.desc(), InvoiceRow.id.desc())
            .limit(1)
        )
        return None if row is None else _invoice_from_row(row)


# ---- cost invoices (received from KSeF) --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CostRecord:
    id: int
    cost: CostInvoice
    xml: bytes
    first_seen_at: datetime
    included_in_revision: int | None
    deduction_override: Decimal | None = None

    @property
    def cash_method(self) -> bool:
        """The seller settles VAT on payment (FA ``P_16`` = 1, "metoda kasowa")."""
        return _CASH_METHOD.search(self.xml) is not None


_CASH_METHOD = re.compile(rb"<(?:[\w.-]+:)?P_16>\s*1\s*</")


def _cost_from_row(row: CostInvoiceRow) -> CostRecord:
    groups = tuple(
        VatGroup(
            g["label"],
            Money(Decimal(g["net"]), Currency.PLN),
            Money(Decimal(g["vat"]), Currency.PLN),
        )
        for g in json.loads(row.groups)
    )
    cost = CostInvoice(
        ksef_number=row.ksef_number,
        seller_name=row.seller_name,
        number=row.number,
        issue_date=row.issue_date,
        net=Money(row.net, Currency.PLN),
        vat=Money(row.vat, Currency.PLN),
        acquired_on=row.acquired_on,
        seller_nip=row.seller_nip,
        invoice_type=row.invoice_type,
        groups=groups,
    )
    return CostRecord(
        row.id,
        cost,
        row.xml,
        row.first_seen_at,
        row.included_in_revision,
        row.vat_deduction_percent,
    )


class CostRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def add_if_new(self, cost: CostInvoice, xml: bytes, now: datetime) -> bool:
        """Store a received invoice; returns False when its KSeF number is already known."""
        exists = self.session.scalar(
            select(CostInvoiceRow.id).where(CostInvoiceRow.ksef_number == cost.ksef_number)
        )
        if exists is not None:
            return False
        self.session.add(
            CostInvoiceRow(
                ksef_number=cost.ksef_number,
                seller_name=cost.seller_name,
                seller_nip=cost.seller_nip,
                number=cost.number,
                issue_date=cost.issue_date,
                acquired_on=cost.acquired_on or cost.issue_date,
                net=cost.net.amount,
                vat=cost.vat.amount,
                invoice_type=cost.invoice_type,
                groups=json.dumps(
                    [
                        {"label": g.label, "net": str(g.net.amount), "vat": str(g.vat.amount)}
                        for g in cost.groups
                    ]
                ),
                xml=xml,
                first_seen_at=now,
            )
        )
        self.session.flush()
        return True

    def all(self, *, only_open: bool = False) -> list[CostRecord]:
        query = select(CostInvoiceRow)
        if only_open:
            query = query.where(CostInvoiceRow.included_in_revision.is_(None))
        query = query.order_by(CostInvoiceRow.acquired_on.desc(), CostInvoiceRow.id.desc())
        return [_cost_from_row(r) for r in self.session.scalars(query)]

    def for_period(self, period: Period) -> list[CostRecord]:
        """Cost invoices received (KSeF number date) in ``period``."""
        query = select(CostInvoiceRow).where(
            CostInvoiceRow.acquired_on >= period.first_day,
            CostInvoiceRow.acquired_on <= period.last_day,
        )
        return [_cost_from_row(r) for r in self.session.scalars(query)]

    def get_by_ksef(self, ksef_number: str) -> CostRecord | None:
        row = self.session.scalar(
            select(CostInvoiceRow).where(CostInvoiceRow.ksef_number == ksef_number)
        )
        return None if row is None else _cost_from_row(row)

    def xml(self, ksef_number: str) -> bytes | None:
        """The original document as KSeF delivered it."""
        return self.session.scalar(
            select(CostInvoiceRow.xml).where(CostInvoiceRow.ksef_number == ksef_number)
        )

    def set_deduction(self, ksef_number: str, percent: Decimal | None) -> bool:
        """Set (or with None clear) the VAT deduction override of one invoice; False if unknown."""
        row = self.session.scalar(
            select(CostInvoiceRow).where(CostInvoiceRow.ksef_number == ksef_number)
        )
        if row is None:
            return False
        row.vat_deduction_percent = percent
        self.session.flush()
        return True

    def mark_included(self, ksef_numbers: list[str], revision: int) -> None:
        """Remember in which booking revision each invoice was last included."""
        rows = self.session.scalars(
            select(CostInvoiceRow).where(CostInvoiceRow.ksef_number.in_(ksef_numbers))
        )
        for row in rows:
            row.included_in_revision = revision
        self.session.flush()

    def count(self) -> int:
        return len(self.session.scalars(select(CostInvoiceRow.id)).all())


# ---- synchronization state ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class SyncState:
    high_water_mark: datetime | None = None
    last_success_at: datetime | None = None
    last_error: str | None = None


@dataclass(frozen=True, slots=True)
class SyncRun:
    started_at: datetime
    finished_at: datetime
    status: str  # ok | error
    trigger: str  # start | manual
    fetched: int
    new: int
    problems: tuple[str, ...] = ()


class SyncRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def state(self) -> SyncState:
        row = self.session.get(SyncStateRow, 1)
        if row is None:
            return SyncState()
        return SyncState(row.high_water_mark, row.last_success_at, row.last_error)

    def save_state(self, state: SyncState) -> None:
        row = self.session.get(SyncStateRow, 1) or SyncStateRow(id=1)
        row.high_water_mark = state.high_water_mark
        row.last_success_at = state.last_success_at
        row.last_error = state.last_error
        self.session.add(row)
        self.session.flush()

    def add_run(self, run: SyncRun) -> None:
        self.session.add(
            SyncRunRow(
                started_at=run.started_at,
                finished_at=run.finished_at,
                status=run.status,
                trigger=run.trigger,
                fetched=run.fetched,
                new=run.new,
                problems=json.dumps(list(run.problems)),
            )
        )
        self.session.flush()

    def last_run(self) -> SyncRun | None:
        row = self.session.scalar(select(SyncRunRow).order_by(SyncRunRow.id.desc()).limit(1))
        if row is None:
            return None
        return SyncRun(
            row.started_at,
            row.finished_at,
            row.status,
            row.trigger,
            row.fetched,
            row.new,
            tuple(json.loads(row.problems)),
        )

    def run_count(self) -> int:
        return len(self.session.scalars(select(SyncRunRow.id)).all())
