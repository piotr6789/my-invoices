"""Relational schema. Issued invoices keep snapshots of seller and buyer data, so later edits to a
contractor or the seller profile never change an invoice that was already issued."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from myinvoices.db.base import Base, DecimalText, UtcDateTime


class SellerRow(Base):
    """Singleton row (id = 1): the owner's company profile."""

    __tablename__ = "seller_profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    nip: Mapped[str] = mapped_column(String(10))
    address: Mapped[str] = mapped_column(String(300))
    phone: Mapped[str] = mapped_column(String(40), default="")
    bank_name: Mapped[str] = mapped_column(String(120), default="")
    swift: Mapped[str] = mapped_column(String(20), default="")
    bank_account: Mapped[str] = mapped_column(String(60))
    payment_term_days: Mapped[int] = mapped_column(Integer, default=14)


class ContractorRow(Base):
    __tablename__ = "contractors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    nip: Mapped[str] = mapped_column(String(10), unique=True)
    address: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())


class InvoiceRow(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        UniqueConstraint(
            "number_year", "number_month", "number_seq", "number_kind", name="uq_invoices_number"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contractor_id: Mapped[int] = mapped_column(ForeignKey("contractors.id"), index=True)
    status: Mapped[str] = mapped_column(String(10), index=True)
    number_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    number_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    number_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    number_kind: Mapped[str] = mapped_column(String(3), default="", server_default="")
    # set on correcting invoices only
    corrects_id: Mapped[int | None] = mapped_column(
        ForeignKey("invoices.id", name="fk_invoices_corrects_id_invoices"), nullable=True
    )
    correction_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    correction_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    correction_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    issue_date: Mapped[date] = mapped_column(Date, index=True)
    sale_date: Mapped[date] = mapped_column(Date)
    payment_term_days: Mapped[int] = mapped_column(Integer)
    vat_method: Mapped[str] = mapped_column(String(20))
    ksef_number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime())
    issued_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)

    # KSeF submission state (the KSeF number itself lives in ksef_number)
    ksef_state: Mapped[str] = mapped_column(String(10), default="none", server_default="none")
    ksef_reference: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ksef_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    ksef_sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    ksef_xml: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    ksef_upo: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)

    # snapshots, refreshed while the invoice is a draft and frozen at issue time
    buyer_name: Mapped[str] = mapped_column(String(200))
    buyer_nip: Mapped[str] = mapped_column(String(10))
    buyer_address: Mapped[str] = mapped_column(String(300))
    seller_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    seller_nip: Mapped[str | None] = mapped_column(String(10), nullable=True)
    seller_address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    seller_phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    seller_bank_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    seller_swift: Mapped[str | None] = mapped_column(String(20), nullable=True)
    seller_bank_account: Mapped[str | None] = mapped_column(String(60), nullable=True)

    lines: Mapped[list[InvoiceLineRow]] = relationship(
        back_populates="invoice",
        cascade="all, delete-orphan",
        order_by="InvoiceLineRow.position",
    )
    corrects: Mapped[InvoiceRow | None] = relationship(remote_side=[id])  # noqa: A003 - the column above


class InvoiceLineRow(Base):
    __tablename__ = "invoice_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(300))
    quantity: Mapped[Decimal] = mapped_column(DecimalText(40))
    unit: Mapped[str] = mapped_column(String(20), default="")
    unit_net: Mapped[Decimal] = mapped_column(DecimalText(40))
    vat_label: Mapped[str] = mapped_column(String(10))
    vat_percent: Mapped[Decimal] = mapped_column(DecimalText(10))
    # Lump-sum income tax rate of the line in percent; NULL = the rate from the tax rules.
    income_tax_rate: Mapped[Decimal | None] = mapped_column(DecimalText(10), nullable=True)
    # True for the "before" lines of a correcting invoice
    before: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    invoice: Mapped[InvoiceRow] = relationship(back_populates="lines")


class CostInvoiceRow(Base):
    """A purchase invoice received from KSeF; the unique KSeF number makes fetching idempotent."""

    __tablename__ = "cost_invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ksef_number: Mapped[str] = mapped_column(String(36), unique=True)
    seller_name: Mapped[str] = mapped_column(String(300))
    seller_nip: Mapped[str] = mapped_column(String(20), default="")
    number: Mapped[str] = mapped_column(String(100))
    issue_date: Mapped[date] = mapped_column(Date)
    acquired_on: Mapped[date] = mapped_column(Date, index=True)
    net: Mapped[Decimal] = mapped_column(DecimalText(40))
    vat: Mapped[Decimal] = mapped_column(DecimalText(40))
    invoice_type: Mapped[str] = mapped_column(String(20), default="VAT")
    groups: Mapped[str] = mapped_column(Text, default="[]")  # JSON list of {label, net, vat}
    xml: Mapped[bytes] = mapped_column(LargeBinary)
    first_seen_at: Mapped[datetime] = mapped_column(UtcDateTime())
    included_in_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    vat_deduction_percent: Mapped[Decimal | None] = mapped_column(DecimalText(10), nullable=True)


class SyncStateRow(Base):
    """Singleton row (id = 1): where the next KSeF fetch continues."""

    __tablename__ = "ksef_sync_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    high_water_mark: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class SyncRunRow(Base):
    """One synchronization attempt, kept as an audit trail and for the "last sync" display."""

    __tablename__ = "ksef_sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(UtcDateTime())
    finished_at: Mapped[datetime] = mapped_column(UtcDateTime())
    status: Mapped[str] = mapped_column(String(10))
    trigger: Mapped[str] = mapped_column(String(10), default="manual")
    fetched: Mapped[int] = mapped_column(Integer, default=0)
    new: Mapped[int] = mapped_column(Integer, default=0)
    problems: Mapped[str] = mapped_column(Text, default="[]")  # JSON list of messages


class TaxSettingsRow(Base):
    """Singleton row (id = 1): the tax conditions the owner configures."""

    __tablename__ = "tax_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    income_tax_rate: Mapped[Decimal] = mapped_column(DecimalText(10), default=Decimal(12))
    default_vat_deduction_percent: Mapped[Decimal] = mapped_column(
        DecimalText(10), default=Decimal(100)
    )


class ZusEntryRow(Base):
    """ZUS contributions valid from a month until the next entry."""

    __tablename__ = "zus_entries"
    __table_args__ = (UniqueConstraint("effective_year", "effective_month", name="uq_zus_from"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    effective_year: Mapped[int] = mapped_column(Integer)
    effective_month: Mapped[int] = mapped_column(Integer)
    social: Mapped[Decimal] = mapped_column(DecimalText(20))
    health: Mapped[Decimal] = mapped_column(DecimalText(20))
    labor_fund: Mapped[Decimal] = mapped_column(DecimalText(20), default=Decimal(0))


class ContributionPaymentRow(Base):
    """A ZUS payment actually made (from the eZUS history); drives the income tax deduction."""

    __tablename__ = "contribution_payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    paid_on: Mapped[date] = mapped_column(Date, index=True)
    social: Mapped[Decimal] = mapped_column(DecimalText(20))
    health: Mapped[Decimal] = mapped_column(DecimalText(20))
    labor_fund: Mapped[Decimal] = mapped_column(DecimalText(20), default=Decimal(0))


class JpkProfileRow(Base):
    """Singleton row (id = 1): the owner's data the JPK files need, as a JSON object."""

    __tablename__ = "jpk_profile"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[str] = mapped_column(Text)


class AnnualContributionRow(Base):
    """Contributions really paid in a calendar year, as the annual tax return needs them."""

    __tablename__ = "annual_contributions"

    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    social: Mapped[Decimal] = mapped_column(DecimalText(20))
    health: Mapped[Decimal] = mapped_column(DecimalText(20))


class PayeeAccountRow(Base):
    """Where each obligation is paid (stored only in the local database, never in git)."""

    __tablename__ = "payee_accounts"

    kind: Mapped[str] = mapped_column(String(20), primary_key=True)
    account: Mapped[str] = mapped_column(String(60))


class DeductionRuleRow(Base):
    """A default VAT deduction percentage for every invoice of one seller (by NIP)."""

    __tablename__ = "deduction_rules"

    seller_nip: Mapped[str] = mapped_column(String(20), primary_key=True)
    percent: Mapped[Decimal] = mapped_column(DecimalText(10))
    note: Mapped[str] = mapped_column(String(200), default="")
    excluded_line: Mapped[str] = mapped_column(String(100), default="", server_default="")


class MonthStateRow(Base):
    """The owner's declaration that all invoices of a month are issued."""

    __tablename__ = "month_states"

    year: Mapped[int] = mapped_column(Integer, primary_key=True)
    month: Mapped[int] = mapped_column(Integer, primary_key=True)
    completed_at: Mapped[datetime | None] = mapped_column(UtcDateTime(), nullable=True)


class BookingRevisionRow(Base):
    """An immutable booking revision of a month (append-only)."""

    __tablename__ = "booking_revisions"
    __table_args__ = (UniqueConstraint("year", "month", "number", name="uq_revision"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer, index=True)
    month: Mapped[int] = mapped_column(Integer)
    number: Mapped[int] = mapped_column(Integer)
    booked_at: Mapped[datetime] = mapped_column(UtcDateTime())
    invoice_numbers: Mapped[str] = mapped_column(Text)  # JSON list
    cost_ids: Mapped[str] = mapped_column(Text)  # JSON list of KSeF numbers
    obligations: Mapped[str] = mapped_column(Text)  # JSON list of obligations
    fingerprint: Mapped[str] = mapped_column(String(64))


class ReferenceFigureRow(Base):
    """An amount from another system (inFakt) for one obligation, used to calibrate the engine."""

    __tablename__ = "reference_figures"
    __table_args__ = (UniqueConstraint("year", "month", "kind", name="uq_reference"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))
    amount: Mapped[str] = mapped_column(String(32))  # a Decimal as text, never a float


class ObligationPaymentRow(Base):
    """The "paid" marker of one obligation of a month."""

    __tablename__ = "obligation_payments"
    __table_args__ = (UniqueConstraint("year", "month", "kind", name="uq_payment"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    year: Mapped[int] = mapped_column(Integer)
    month: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(20))
    paid_at: Mapped[datetime] = mapped_column(UtcDateTime())
