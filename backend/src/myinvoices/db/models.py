"""Relational schema. Issued invoices keep snapshots of seller and buyer data, so later edits to a
contractor or the seller profile never change an invoice that was already issued."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from myinvoices.db.base import Base, DecimalText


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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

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
