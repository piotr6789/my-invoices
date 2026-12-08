"""An invoice KSeF does not have goes back to a draft, is fixed and issued again."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from myinvoices.db.repositories import InvoiceRecord, InvoiceRepository
from myinvoices.services.errors import ServiceError
from myinvoices.services.invoicing import InvoiceInput, InvoicingService
from tests.integration.test_month_service import clock, issue, line, world

__all__ = ["world"]

DAY = date(2026, 10, 30)


def rejected(db_session: Session, world: dict[str, int]) -> InvoiceRecord:
    issue(db_session, world["acme"], DAY, [line("Work", "10", "100.00")])
    invoices = InvoiceRepository(db_session)
    record = invoices.search()[0]
    return invoices.set_ksef_state(record.id, state="rejected", error="bad content")


def fix(service: InvoicingService, record: InvoiceRecord, day: date = DAY) -> InvoiceRecord:
    service.update_draft(
        record.id,
        InvoiceInput(record.contractor_id, day, day, 14, (line("Work", "12", "100.00"),)),
    )
    return service.issue(record.id)


def test_the_fixed_invoice_keeps_its_number(db_session: Session, world: dict[str, int]) -> None:
    record = rejected(db_session, world)
    service = InvoicingService(db_session, clock)
    draft = service.reopen(record.id)
    assert not draft.invoice.is_issued
    assert draft.ksef.state == "none"
    again = fix(service, record)
    assert str(again.invoice.number) == "1/10/2026"
    assert again.invoice.totals.net.amount == 1200


def test_a_taken_number_can_be_skipped(db_session: Session, world: dict[str, int]) -> None:
    record = rejected(db_session, world)
    service = InvoicingService(db_session, clock)
    service.reopen(record.id, renumber=True)
    again = fix(service, record)
    assert str(again.invoice.number) == "2/10/2026"
    assert again.ksef.state == "none"


def test_moving_it_to_another_month_numbers_it_there(
    db_session: Session, world: dict[str, int]
) -> None:
    record = rejected(db_session, world)
    service = InvoicingService(db_session, clock)
    service.reopen(record.id)
    assert str(fix(service, record, date(2026, 11, 2)).invoice.number) == "1/11/2026"


def test_an_unsent_invoice_can_be_taken_back(db_session: Session, world: dict[str, int]) -> None:
    issue(db_session, world["acme"], DAY, [line("Work", "10", "100.00")])
    record = InvoiceRepository(db_session).search()[0]
    service = InvoicingService(db_session, clock)
    service.reopen(record.id)
    assert str(fix(service, record).invoice.number) == "1/10/2026"


@pytest.mark.parametrize("state", ["pending", "accepted", "imported"])
def test_an_invoice_ksef_may_have_stays_locked(
    db_session: Session, world: dict[str, int], state: str
) -> None:
    issue(db_session, world["acme"], DAY, [line("Work", "10", "100.00")])
    invoices = InvoiceRepository(db_session)
    record = invoices.search()[0]
    invoices.set_ksef_state(record.id, state=state)
    with pytest.raises(ServiceError, match="niewysłaną"):
        InvoicingService(db_session, clock).reopen(record.id)


def test_the_page_offers_fixing_instead_of_correcting(client: TestClient) -> None:
    from tests.integration.test_ksef_ui import issued_invoice

    issued_invoice(client)
    assert "Cofnij do szkicu" in client.get("/invoices/1").text
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        InvoiceRepository(session).set_ksef_state(1, state="rejected", error="bad content")
        session.commit()
    page = client.get("/invoices/1").text
    assert "Popraw odrzuconą fakturę" in page
    assert "Utwórz korektę" not in page
    editor = client.post("/invoices/1/reopen").text
    assert "Poprawiasz wystawioną wcześniej fakturę" in editor
