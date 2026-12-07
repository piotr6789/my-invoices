"""JPK_V7M, JPK_EWP and JPK_FA: schema validity, the figures and the pages."""

from datetime import date

import pytest
from fastapi.testclient import TestClient
from lxml import etree
from sqlalchemy.orm import Session

from myinvoices.db.repositories import InvoiceRepository
from myinvoices.domain.period import Period
from myinvoices.services.errors import ServiceError
from myinvoices.services.invoicing import InvoiceInput, InvoicingService
from myinvoices.services.jpk import JpkService
from tests.integration.test_month_service import add_cost, clock, issue, line, world

__all__ = ["world"]

OCT = Period(2026, 10)
SALE_KSEF = "1111111111-20261031-010000000001-AA"  # privacy-ignore
COST_KSEF = "1111111111-20261005-010000000002-BB"  # privacy-ignore
FIX_KSEF = "1111111111-20261201-010000000003-CC"  # privacy-ignore
PROFILE = {
    "tax_office": "0202",
    "first_name": "Jan",
    "last_name": "Testowy",
    "birth_date": "1990-01-01",
    "email": "jan@example.com",
    "voivodeship": "dolnośląskie",
    "county": "Wrocław",
    "commune": "Wrocław",
    "street": "Testowa",
    "house": "1",
    "flat": "",
    "city": "Wrocław",
    "postal_code": "50-001",
}


def prepared(db_session: Session, world: dict[str, int]) -> JpkService:
    issue(db_session, world["acme"], date(2026, 10, 31), [line("Work", "100", "100.50")])
    invoices = InvoiceRepository(db_session)
    record = invoices.search()[0]
    invoices.set_ksef_state(record.id, state="accepted", ksef_number=SALE_KSEF)
    add_cost(db_session, ksef=COST_KSEF, day="2026-10-05", vat="23.00")
    service = JpkService(db_session, clock)
    service.save_profile(PROFILE)
    return service


def values(xml: bytes, name: str) -> list[str]:
    return [e.text or "" for e in etree.fromstring(xml).iter("{*}" + name)]


def test_the_vat_file_is_valid_and_declares_whole_zloty(
    db_session: Session, world: dict[str, int]
) -> None:
    xml = prepared(db_session, world).v7m(OCT).content  # raises if the schema refuses it
    assert values(xml, "P_19") == ["10050"]
    assert values(xml, "P_20") == ["2312"]
    assert values(xml, "K_20") == ["2311.50"]
    assert values(xml, "P_43") == ["23"]
    assert values(xml, "P_51") == ["2289"]
    assert values(xml, "LiczbaWierszyZakupow") == ["1"]


def test_the_ledger_and_invoice_files_are_valid_and_cover_corrections(
    db_session: Session, world: dict[str, int]
) -> None:
    service = prepared(db_session, world)
    invoicing = InvoicingService(db_session, clock)
    first = InvoiceRepository(db_session).search()[0]
    draft = invoicing.start_correction(first.id, "Hours", mistake=True, today=date(2026, 12, 1))
    invoicing.update_draft(
        draft.id,
        InvoiceInput(
            first.contractor_id,
            date(2026, 12, 1),
            date(2026, 10, 31),
            14,
            (line("Work", "90", "100.50"),),
        ),
    )
    invoicing.issue(draft.id)
    with pytest.raises(ServiceError, match="numeru KSeF"):
        service.v7m(OCT)
    InvoiceRepository(db_session).set_ksef_state(draft.id, state="accepted", ksef_number=FIX_KSEF)

    ledger = service.ewp(2026).content
    assert values(ledger, "SumaPrzychodow") == ["9045.00"]
    assert values(ledger, "K_9") == ["12", "12"]

    full = service.fa(Period(2026, 1), Period(2026, 12)).content
    assert values(full, "LiczbaFaktur") == ["2"]
    assert values(full, "RodzajFaktury") == ["VAT", "KOREKTA"]
    assert values(full, "WartoscWierszyFaktur") == ["9045.00"]


def test_missing_data_is_explained(db_session: Session, world: dict[str, int]) -> None:
    service = JpkService(db_session, clock)
    with pytest.raises(ServiceError, match="dane do JPK"):
        service.v7m(OCT)
    with pytest.raises(ServiceError, match="Uzupełnij"):
        service.save_profile({})
    service.save_profile(PROFILE)
    with pytest.raises(ServiceError, match="od lutego 2026"):
        service.v7m(Period(2026, 1))
    with pytest.raises(ServiceError, match="nie ma żadnych dokumentów"):
        service.v7m(OCT)
    with pytest.raises(ServiceError, match="nie ma przychodów"):
        service.ewp(2026)


def test_the_page_saves_the_data_and_reports_problems(client: TestClient) -> None:
    assert "Pliki JPK" in client.get("/jpk").text
    assert client.post("/jpk", data={}).status_code == 400
    assert "Testowy" in client.post("/jpk", data=PROFILE).text
    for url in ("v7m.xml?period=2026-10", "ewp.xml?year=2026", "fa.xml?start=2026-01&end=2026-02"):
        assert client.get(f"/jpk/{url}").status_code == 409
