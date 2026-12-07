"""The receipt of a sent invoice, and cancelling an invoice with a correction to zero."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from myinvoices.db.repositories import InvoiceRepository
from myinvoices.domain.period import Period
from myinvoices.integrations.ksef.fa3_builder import build_fa3_xml
from myinvoices.integrations.ksef.fake import FakeKsefClient
from myinvoices.integrations.ksef.xsd import validate_fa3
from myinvoices.pdf.invoice_pdf import render_invoice_pdf
from myinvoices.services.errors import ServiceError
from myinvoices.services.invoicing import InvoicingService
from myinvoices.services.ksef_send import KsefSendService
from tests.integration.test_month_service import clock, issue, line, world

__all__ = ["world"]


def test_a_cancelled_invoice_nets_to_zero_and_can_be_sent(
    db_session: Session, world: dict[str, int]
) -> None:
    issue(db_session, world["acme"], date(2026, 10, 31), [line("Work", "100", "100.00")])
    invoices = InvoiceRepository(db_session)
    first = invoices.search()[0]
    service = InvoicingService(db_session, clock)
    draft = service.start_correction(
        first.id, "Wrong buyer", mistake=True, today=date(2026, 12, 1), to_zero=True
    )
    issued = service.issue(draft.id).invoice
    assert issued.period == Period(2026, 10)
    assert issued.totals.net.amount == -first.invoice.totals.net.amount
    assert issued.totals.gross.amount == -first.invoice.totals.gross.amount
    assert validate_fa3(build_fa3_xml(issued, created_at=clock())) == []
    assert render_invoice_pdf(issued).startswith(b"%PDF")
    with pytest.raises(ServiceError, match="do zera"):
        service.start_correction(
            first.id, "Again", mistake=True, today=date(2026, 12, 2), to_zero=True
        )


def test_zero_is_refused_on_an_ordinary_invoice(db_session: Session, world: dict[str, int]) -> None:
    with pytest.raises(ServiceError, match="większa od zera"):
        issue(db_session, world["acme"], date(2026, 10, 31), [line("Work", "0", "100.00")])


def test_the_receipt_is_kept_after_acceptance(db_session: Session, world: dict[str, int]) -> None:
    issue(db_session, world["acme"], date(2026, 10, 31), [line("Work", "10", "100.00")])
    invoices = InvoiceRepository(db_session)
    record = invoices.search()[0]
    ksef = KsefSendService(db_session, FakeKsefClient(clock), clock)
    with pytest.raises(ServiceError, match="UPO"):
        ksef.upo(record.id)
    ksef.send(record.id)
    assert invoices.ksef_upo(record.id) is not None
    ksef.client = FakeKsefClient(clock)  # KSeF is not asked again
    assert ksef.upo(record.id).startswith(b"<UPO")


def test_the_page_offers_the_receipt_and_the_cancellation(client: TestClient) -> None:
    from tests.integration.test_ksef_ui import issued_invoice

    issued_invoice(client)
    assert "Anuluj fakturę korektą" in client.get("/invoices/1").text
    assert client.get("/invoices/1/ksef/upo.xml").status_code == 409
    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    assert "Pobierz UPO" in client.get("/invoices/1").text
    receipt = client.get("/invoices/1/ksef/upo.xml")
    assert receipt.headers["content-disposition"].startswith('attachment; filename="UPO-')
    cancel = client.post(
        "/invoices/1/correct", data={"reason": "Dwa razy", "zero": "yes"}, follow_redirects=False
    )
    assert cancel.headers["location"].startswith("/invoices/2")
