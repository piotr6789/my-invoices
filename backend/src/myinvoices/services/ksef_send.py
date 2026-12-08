"""Sending issued invoices to KSeF and following their status.

The invoice is serialized to FA(3), validated against the official schema and KSeF's technical rules
*before* anything is sent, submitted through the configured client and then polled. Nothing here
talks to a real environment unless the injected client does (the default client is the fake).
"""

from __future__ import annotations

import contextlib
from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session

from myinvoices.db.repositories import InvoiceRecord, InvoiceRepository, RepositoryError
from myinvoices.integrations.ksef.client import (
    KsefClient,
    KsefError,
    SubmissionState,
)
from myinvoices.integrations.ksef.fa3_builder import Fa3BuildError, build_fa3_xml
from myinvoices.integrations.ksef.xsd import validate_fa3
from myinvoices.services.errors import ServiceError

_BUILD_MESSAGES = {
    "the invoice has no seller data": "Uzupełnij dane sprzedawcy w ustawieniach",
    "only an issued invoice can be sent": "Do KSeF można wysłać tylko wystawioną fakturę",
}


class KsefSendService:
    def __init__(self, session: Session, client: KsefClient, clock: Callable[[], datetime]) -> None:
        self.session = session
        self.invoices = InvoiceRepository(session)
        self.client = client
        self.clock = clock

    def _issued(self, invoice_id: int) -> InvoiceRecord:
        record = self.invoices.get(invoice_id)
        if record is None:
            raise ServiceError("Nie znaleziono faktury")
        if not record.invoice.is_issued:
            raise ServiceError("Do KSeF można wysłać tylko wystawioną fakturę")
        return record

    def send(self, invoice_id: int) -> InvoiceRecord:
        record = self._issued(invoice_id)
        if record.ksef.state == "imported":
            raise ServiceError(
                "To faktura historyczna zaimportowana do aplikacji, nie wysyła się jej do KSeF"
            )
        if record.ksef.state == "accepted":
            raise ServiceError("Ta faktura jest już przyjęta przez KSeF")
        if record.ksef.state == "pending":
            return self.refresh(invoice_id)  # never submit the same invoice twice

        try:
            xml = build_fa3_xml(record.invoice, created_at=self.clock())
        except Fa3BuildError as error:
            raise ServiceError(
                _BUILD_MESSAGES.get(str(error), f"Nie można zbudować XML: {error}")
            ) from error
        problems = validate_fa3(xml)
        if problems:
            raise ServiceError("Faktura nie przechodzi walidacji FA(3):", *problems[:5])

        try:
            reference = self.client.submit_invoice(xml)
        except KsefError as error:
            raise ServiceError(
                f"KSeF niedostępny: {error}",
                "Zanim ponowisz, sprawdź w Aplikacji Podatnika KSeF, czy faktura tam nie dotarła.",
            ) from error
        pending = self.invoices.set_ksef_state(
            invoice_id, state="pending", reference=reference, sent_at=self.clock(), xml=xml
        )
        self.session.commit()  # it has left: remember that whatever happens next
        try:
            return self.refresh(invoice_id)
        except ServiceError:
            return pending  # the status can be checked again later

    def refresh(self, invoice_id: int) -> InvoiceRecord:
        """Poll the submission and store the outcome (accepted with number, or rejected)."""
        record = self._issued(invoice_id)
        reference = record.ksef.reference
        if record.ksef.state == "imported":
            return record  # historical invoices have nothing to poll
        if record.ksef.state == "none" or reference is None:
            raise ServiceError("Ta faktura nie została jeszcze wysłana do KSeF")
        if record.ksef.state in ("accepted", "rejected"):
            return record
        try:
            status = self.client.get_submission_status(reference)
        except KsefError as error:
            raise ServiceError(f"KSeF niedostępny: {error}") from error
        try:
            if status.state is SubmissionState.ACCEPTED:
                accepted = self.invoices.set_ksef_state(
                    invoice_id, state="accepted", ksef_number=status.ksef_number
                )
                with contextlib.suppress(ServiceError):  # it can be downloaded later
                    self.upo(invoice_id)
                return accepted
            if status.state is SubmissionState.REJECTED:
                return self.invoices.set_ksef_state(
                    invoice_id, state="rejected", error=status.reason or "Odrzucona przez KSeF"
                )
        except RepositoryError as error:  # pragma: no cover - guarded by _issued
            raise ServiceError("Nie znaleziono faktury") from error
        return record

    def upo(self, invoice_id: int) -> bytes:
        """The receipt of an accepted invoice: the stored one, else fetched and kept."""
        record = self._issued(invoice_id)
        stored = self.invoices.ksef_upo(invoice_id)
        if stored:
            return stored
        if record.ksef.state != "accepted" or not record.ksef.reference:
            raise ServiceError(
                "UPO jest dostępne dla faktur wysłanych stąd i przyjętych przez KSeF"
            )
        try:
            upo = self.client.get_upo(record.ksef.reference)
        except KsefError as error:
            raise ServiceError(f"Nie udało się pobrać UPO z KSeF: {error}") from error
        self.invoices.set_ksef_upo(invoice_id, upo)
        return upo

    def resend_after_rejection(self, invoice_id: int) -> InvoiceRecord:
        """A rejected invoice may be sent again once the cause was fixed (state back to none)."""
        record = self._issued(invoice_id)
        if record.ksef.state != "rejected":
            raise ServiceError("Tylko odrzuconą fakturę można wysłać ponownie")
        self.invoices.set_ksef_state(invoice_id, state="none", error=None)
        return self.send(invoice_id)
