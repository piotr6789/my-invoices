"""Correcting invoices: numbering, what they change, where they count, XML, PDF and the pages."""

from datetime import date
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from myinvoices.db.repositories import InvoiceRepository
from myinvoices.db.session import session_scope
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.integrations.ksef.fa3_builder import build_fa3_xml
from myinvoices.integrations.ksef.xsd import validate_fa3
from myinvoices.pdf.invoice_pdf import render_invoice_pdf
from myinvoices.services.errors import ServiceError
from myinvoices.services.invoicing import InvoiceInput, InvoicingService
from myinvoices.services.settings import SettingsService
from tests.integration.test_month_service import NOW, clock, issue, line, pln, world
from tests.integration.test_services import SELLER, valid_nip

__all__ = ["world"]  # the fixture is reused from the month tests

AUG = Period(2026, 8)


def original(db_session: Session, world: dict[str, int]) -> int:
    issue(db_session, world["acme"], date(2026, 8, 31), [line("Work", "100", "100")])
    return InvoiceRepository(db_session).search()[0].id


def edited(service: InvoicingService, draft_id: int, quantity: str) -> None:
    record = service.get(draft_id)
    assert record is not None
    service.update_draft(
        draft_id,
        InvoiceInput(
            record.contractor_id,
            record.invoice.issue_date,
            record.invoice.sale_date,
            record.invoice.payment_term_days,
            (line("Work", quantity, "100"),),
        ),
    )


def test_a_correction_counts_only_the_difference_in_the_right_month(
    db_session: Session, world: dict[str, int]
) -> None:
    invoicing = InvoicingService(db_session, clock)
    first = original(db_session, world)
    draft = invoicing.start_correction(first, "Wrong hours", mistake=True, today=date(2026, 12, 1))
    with pytest.raises(ServiceError, match="szkic korekty"):
        invoicing.start_correction(first, "again", mistake=True, today=date(2026, 12, 1))
    with pytest.raises(ServiceError, match="nic nie zmienia"):
        invoicing.issue(draft.id)

    edited(invoicing, draft.id, "90")
    issued = invoicing.issue(draft.id).invoice
    assert str(issued.number) == "1/KOR/12/2026"
    assert issued.period == AUG
    assert (issued.totals.net, issued.totals.vat) == (pln("-1000"), pln("-230"))
    assert issued.revenue_by_rate(Decimal(12)) == {Decimal(12): pln("-1000")}
    assert issued.total_in_words.startswith("minus ")

    # a second correction starts from the corrected state, also when asked on the correction
    later = invoicing.start_correction(draft.id, "Bonus", mistake=False, today=date(2026, 12, 1))
    edited(invoicing, later.id, "95")
    second = invoicing.issue(later.id).invoice
    assert str(second.number) == "2/KOR/12/2026"
    assert second.period == Period(2026, 12)
    assert second.totals.net == pln("500")


def test_the_correction_is_valid_fa3_and_renders(
    db_session: Session, world: dict[str, int]
) -> None:
    invoicing = InvoicingService(db_session, clock)
    first = original(db_session, world)
    draft = invoicing.start_correction(first, "Wrong hours", mistake=True, today=date(2026, 12, 1))
    edited(invoicing, draft.id, "90")
    invoice = invoicing.issue(draft.id).invoice
    xml = build_fa3_xml(invoice, created_at=NOW)
    validate_fa3(xml)
    assert b"<RodzajFaktury>KOR</RodzajFaktury>" in xml
    assert b"<StanPrzed>1</StanPrzed>" in xml
    assert b"<P_13_1>-1000.00</P_13_1>" in xml
    assert render_invoice_pdf(invoice).startswith(b"%PDF")


def test_only_issued_invoices_with_a_reason_can_be_corrected(
    db_session: Session, world: dict[str, int]
) -> None:
    invoicing = InvoicingService(db_session, clock)
    first = original(db_session, world)
    with pytest.raises(ServiceError, match="przyczynę"):
        invoicing.start_correction(first, " ", mistake=True, today=date(2026, 12, 1))
    with pytest.raises(ServiceError, match="Nie znaleziono"):
        invoicing.start_correction(999, "x", mistake=True, today=date(2026, 12, 1))
    draft = invoicing.create_draft(
        InvoiceInput(
            world["acme"], date(2026, 12, 1), date(2026, 12, 1), 14, (line("W", "1", "1"),)
        )
    )
    with pytest.raises(ServiceError, match="tylko wystawioną"):
        invoicing.start_correction(draft.id, "x", mistake=True, today=date(2026, 12, 1))


def test_correction_numbers_parse_and_print() -> None:
    number = InvoiceNumber.parse("1/KOR/08/2026")
    assert (number.correction, str(number)) == (True, "1/KOR/08/2026")


def test_the_button_creates_a_draft_and_explains_refusals(client: TestClient) -> None:
    factory = client.app.state.session_factory  # type: ignore[attr-defined]
    with session_scope(factory) as session:
        settings = SettingsService(session, clock)
        settings.save_seller(**SELLER)
        buyer = settings.add_contractor("Acme Sp. z o.o.", valid_nip("234567891"), "ul. 1").id
        issue(session, buyer, date(2026, 8, 31), [line("Work", "1", "100")])
        first = InvoiceRepository(session).search()[0].id

    assert "Utwórz korektę" in client.get(f"/invoices/{first}").text
    refused = client.post(f"/invoices/{first}/correct", data={"reason": " "})
    assert refused.status_code == 400

    editor = client.post(f"/invoices/{first}/correct", data={"reason": "Wrong price"})
    assert "Korekta faktury 1/08/2026" in editor.text
    assert client.post("/invoices/999/correct", data={"reason": "x"}).status_code == 404
