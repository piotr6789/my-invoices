"""Relational schema. Issued invoices keep snapshots of seller and buyer data, so later edits to a
contractor or the seller profile never change an invoice that was already issued."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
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
        UniqueConstraint("number_year", "number_month", "number_seq", name="uq_invoices_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    contractor_id: Mapped[int] = mapped_column(ForeignKey("contractors.id"), index=True)
    status: Mapped[str] = mapped_column(String(10), index=True)
    number_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    number_month: Mapped[int | None] = mapped_column(Integer, nullable=True)
    number_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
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
