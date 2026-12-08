"""Invoicing use cases: start a draft from last month, save it, issue it, list invoices."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from myinvoices.db.repositories import (
    ContractorRepository,
    InvoiceFilter,
    InvoiceRecord,
    InvoiceRepository,
    RepositoryError,
    SellerRepository,
)
from myinvoices.domain.invoice import (
    DEFAULT_VAT_METHOD,
    Correction,
    Invoice,
    InvoiceError,
    InvoiceLine,
    InvoiceStatus,
)
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.numbering import next_number
from myinvoices.domain.period import Period
from myinvoices.domain.vat import VAT_23, VAT_RATES
from myinvoices.services.errors import ServiceError

DEFAULT_TERM_DAYS = 14


@dataclass(frozen=True, slots=True)
class LineInput:
    name: str
    quantity: Decimal
    unit: str
    unit_net: Decimal
    vat_label: str
    income_tax_rate: Decimal | None = None


@dataclass(frozen=True, slots=True)
class InvoiceInput:
    contractor_id: int
    issue_date: date
    sale_date: date
    payment_term_days: int
    lines: tuple[LineInput, ...]


class InvoicingService:
    def __init__(self, session: Session, clock: Callable[[], datetime]) -> None:
        self.contractors = ContractorRepository(session)
        self.invoices = InvoiceRepository(session)
        self.sellers = SellerRepository(session)
        self.clock = clock

    # -- starting a draft ----------------------------------------------------------------------
    def starting_point(self, contractor_id: int, today: date) -> InvoiceInput:
        """Prefill a new invoice: "copy last month" for the contractor, or a blank first line."""
        if self.contractors.get(contractor_id) is None:
            raise ServiceError("Nie znaleziono kontrahenta")
        seller = self.sellers.get()
        latest = self.invoices.latest_for_contractor(contractor_id)
        if latest is not None:
            source = latest.invoice
            lines = tuple(
                LineInput(
                    ln.name,
                    ln.quantity,
                    ln.unit,
                    ln.unit_net.amount,
                    ln.vat_rate.label,
                    ln.income_tax_rate,
                )
                for ln in source.lines
            )
            term = source.payment_term_days
        else:
            lines = (LineInput("Rozwój oprogramowania", Decimal(1), "godz.", Decimal(0), "23%"),)
            term = seller.payment_term_days if seller else DEFAULT_TERM_DAYS
        return InvoiceInput(contractor_id, today, today, term, lines)

    # -- building and saving -------------------------------------------------------------------
    def _build(self, data: InvoiceInput, *, allow_zero: bool = False) -> Invoice:
        problems: list[str] = []
        contractor = self.contractors.get(data.contractor_id)
        if contractor is None:
            raise ServiceError("Wybierz kontrahenta")
        if not data.lines:
            problems.append("Dodaj co najmniej jedną pozycję")
        lines: list[InvoiceLine] = []
        for index, line in enumerate(data.lines, start=1):
            if line.quantity == 0 and not allow_zero:
                problems.append(f"Pozycja {index}: {_translate('quantity must be positive')}")
                continue
            try:
                lines.append(
                    InvoiceLine(
                        line.name,
                        line.quantity,
                        line.unit,
                        Money(line.unit_net, Currency.PLN),
                        VAT_RATES.get(line.vat_label, VAT_23),
                        line.income_tax_rate,
                    )
                )
            except ValueError as error:
                problems.append(f"Pozycja {index}: {_translate(str(error))}")
        if data.payment_term_days < 0:
            problems.append("Termin płatności nie może być ujemny")
        if problems:
            raise ServiceError(*problems)
        return Invoice(
            contractor.contractor,
            data.issue_date,
            data.sale_date,
            data.payment_term_days,
            tuple(lines),
            vat_method=DEFAULT_VAT_METHOD,
            seller=self.sellers.get(),
        )

    def start_correction(
        self, invoice_id: int, reason: str, *, mistake: bool, today: date, to_zero: bool = False
    ) -> InvoiceRecord:
        """A draft correcting an issued invoice, prefilled with its current lines.

        A mistake on the original counts in the original's month, a later change (such as a
        discount) in the month the correction is issued.
        """
        record = self.invoices.get(invoice_id)
        if record is None:
            raise ServiceError("Nie znaleziono faktury")
        original_id = self.invoices.original_id(invoice_id) or invoice_id
        original = self.invoices.get(original_id)
        if original is None or not original.invoice.is_issued:
            raise ServiceError("Korygować można tylko wystawioną fakturę")
        earlier = self.invoices.corrections_of(original_id)
        if any(not c.invoice.is_issued for c in earlier):
            raise ServiceError("Ta faktura ma już szkic korekty")
        if not reason.strip():
            raise ServiceError("Podaj przyczynę korekty")
        source = (earlier[-1] if earlier else original).invoice
        first = original.invoice
        lines = source.lines
        if to_zero:
            if all(line.quantity == 0 for line in source.lines):
                raise ServiceError("Ta faktura jest już skorygowana do zera")
            lines = tuple(replace(line, quantity=Decimal(0)) for line in source.lines)
        correction = Correction(
            str(first.number),
            first.issue_date,
            first.ksef_number,
            reason.strip()[:300],
            source.lines,
            first.period if mistake else Period.of(today),
        )
        draft = Invoice(
            source.contractor,
            today,
            first.sale_date,
            first.payment_term_days,
            lines,
            vat_method=first.vat_method,
            seller=self.sellers.get(),
            correction=correction,
        )
        return self.invoices.add_correction_draft(
            original_id, original.contractor_id, draft, self.clock()
        )

    def create_draft(self, data: InvoiceInput) -> InvoiceRecord:
        invoice = self._build(data)
        return self.invoices.add_draft(data.contractor_id, invoice, self.clock())

    def update_draft(self, invoice_id: int, data: InvoiceInput) -> InvoiceRecord:
        record = self.invoices.get(invoice_id)
        correcting = record is not None and record.invoice.correction is not None
        invoice = self._build(data, allow_zero=correcting)
        if record is not None and record.invoice.correction is not None:
            # the buyer of a correction is the buyer of the corrected invoice
            invoice = replace(
                invoice,
                contractor=record.invoice.contractor,
                correction=record.invoice.correction,
            )
        if record is not None:
            invoice = replace(invoice, number=record.invoice.number)  # kept when reopened
        try:
            return self.invoices.update_draft(invoice_id, invoice)
        except RepositoryError as error:
            raise ServiceError(_repository_message(error)) from error

    def reopen(self, invoice_id: int, *, renumber: bool = False) -> InvoiceRecord:
        """KSeF does not have it (never sent, or refused): edit it and issue it again."""
        record = self.invoices.get(invoice_id)
        if record is None:
            raise ServiceError("Nie znaleziono faktury")
        if not record.invoice.is_issued or record.ksef.state not in ("none", "rejected"):
            raise ServiceError("Cofnąć można tylko fakturę niewysłaną albo odrzuconą przez KSeF")
        if self.invoices.corrections_of(invoice_id):
            raise ServiceError("Ta faktura ma korektę: usuń najpierw jej szkic")
        return self.invoices.reopen(invoice_id, renumber=renumber)

    def delete_draft(self, invoice_id: int) -> None:
        try:
            self.invoices.delete_draft(invoice_id)
        except RepositoryError as error:
            raise ServiceError(_repository_message(error)) from error

    # -- issuing -------------------------------------------------------------------------------
    def issue(self, invoice_id: int) -> InvoiceRecord:
        """Number the draft, freeze fresh seller and buyer snapshots and lock it."""
        record = self.invoices.get(invoice_id)
        if record is None:
            raise ServiceError("Nie znaleziono faktury")
        if record.invoice.is_issued:
            raise ServiceError("Ta faktura jest już wystawiona")
        seller = self.sellers.get()
        if seller is None:
            raise ServiceError("Uzupełnij dane sprzedawcy w ustawieniach, zanim wystawisz fakturę")
        contractor = self.contractors.get(record.contractor_id)
        if contractor is None:
            raise ServiceError("Nie znaleziono kontrahenta")
        fresh = Invoice(
            contractor.contractor,
            record.invoice.issue_date,
            record.invoice.sale_date,
            record.invoice.payment_term_days,
            record.invoice.lines,
            vat_method=record.invoice.vat_method,
            seller=seller,
            correction=record.invoice.correction,
        )
        if fresh.correction is not None:
            fresh = replace(fresh, contractor=record.invoice.contractor)
        issue_month = Period.of(fresh.issue_date)
        reserved = record.invoice.number  # set only on a reopened invoice
        if reserved and reserved.period == issue_month and record.ksef.state != "renumber":
            number = reserved
        else:
            number = next_number(
                self.invoices.issued_numbers(), issue_month, correction=fresh.correction is not None
            )
        try:
            issued = fresh.issue(number)
        except InvoiceError as error:
            raise ServiceError(_translate(str(error))) from error
        return self.invoices.mark_issued(invoice_id, issued, self.clock())

    # -- reading -------------------------------------------------------------------------------
    def get(self, invoice_id: int) -> InvoiceRecord | None:
        return self.invoices.get(invoice_id)

    def search(
        self,
        period: Period | None = None,
        contractor_id: int | None = None,
        status: str | None = None,
    ) -> list[InvoiceRecord]:
        return self.invoices.search(
            InvoiceFilter(period, contractor_id, InvoiceStatus(status) if status else None)
        )

    def months_with_invoices(self) -> Sequence[Period]:
        # The list is filtered by issue date, so its month picker offers issue months.
        months = {Period.of(r.invoice.issue_date) for r in self.invoices.search()}
        return sorted(months, reverse=True)


_TRANSLATIONS = {
    "line name is required": "podaj nazwę",
    "quantity must be positive": "ilość musi być większa od zera",
    "cannot issue an invoice without lines": "faktura nie ma pozycji",
    "the correction changes nothing": "Korekta nic nie zmienia: popraw pozycje",
}


def _translate(message: str) -> str:
    if message in _TRANSLATIONS:
        return _TRANSLATIONS[message]
    if message.startswith("number ") and "does not match" in message:
        return "numer nie pasuje do miesiąca wystawienia"
    return message


def _repository_message(error: RepositoryError) -> str:
    text = str(error)
    if "immutable" in text or "only drafts" in text:
        return "Wystawionej faktury nie można zmieniać ani usuwać"
    return "Nie znaleziono faktury"
