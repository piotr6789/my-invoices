"""The PDF of an issued invoice, the same for the download button and the archive."""

from __future__ import annotations

from sqlalchemy.orm import Session

from myinvoices.db.repositories import InvoiceRecord, InvoiceRepository
from myinvoices.integrations.ksef.qr import verification_url
from myinvoices.pdf.invoice_pdf import render_invoice_pdf


def invoice_pdf(session: Session, record: InvoiceRecord, ksef_env: str) -> bytes:
    """With the KSeF verification QR code when the invoice was accepted by a real environment."""
    invoice = record.invoice
    xml = InvoiceRepository(session).ksef_xml(record.id)
    qr_payload = None
    if record.ksef.state == "accepted" and ksef_env != "fake" and xml and invoice.seller:
        qr_payload = verification_url(ksef_env, invoice.seller.nip.digits, invoice.issue_date, xml)
    return render_invoice_pdf(invoice, qr_payload=qr_payload)
