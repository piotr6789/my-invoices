import re
from datetime import UTC, date, datetime
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from myinvoices.domain.contractor import Contractor, Nip
from myinvoices.domain.invoice import Invoice, InvoiceLine
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.domain.seller import SellerProfile
from myinvoices.domain.vat import VAT_8, VAT_23
from myinvoices.pdf.invoice_pdf import render_invoice_pdf
from tests.integration.test_invoicing_ui import (
    ACME,
    SELLER_FORM,
    add_contractor,
    invoice_form,
    setup_seller,
)


def nip(first_nine: str) -> Nip:
    control = Nip.checksum_digit(first_nine)
    assert control is not None
    return Nip(f"{first_nine}{control}")


def seller() -> SellerProfile:
    return SellerProfile(
        "Jan Przykładowy",
        nip("123456321"),
        "ul. Przykładowa 1, 00-000 Miasto",
        "000000000",
        "Bank Demo S.A.",
        "DEMOPLPP",
        "demo-account-1",
    )


def pln(value: str) -> Money:
    return Money.of(value, Currency.PLN)


def reference_invoice(extra_lines: int = 0, ksef: str | None = None) -> Invoice:
    lines = [
        InvoiceLine("Rozwój oprogramowania", Decimal(176), "godz.", pln("120.00"), VAT_23),
        InvoiceLine("Dyżury programistyczne", Decimal(1), "szt.", pln("4000.00"), VAT_23),
    ]
    lines += [
        InvoiceLine(f"Pozycja dodatkowa {i}", Decimal("2.5"), "szt.", pln("10.00"), VAT_8)
        for i in range(extra_lines)
    ]
    draft = Invoice(
        Contractor("Acme Sp. z o.o.", nip("234567891"), "ul. Testowa 2, 00-001 Miasto"),
        date(2026, 10, 30),
        date(2026, 10, 30),
        14,
        tuple(lines),
        seller=seller(),
    )
    issued = draft.issue(InvoiceNumber(1, Period(2026, 10)))
    return issued.with_ksef_number(ksef) if ksef else issued


def text_of(pdf: bytes) -> str:
    reader = PdfReader(BytesIO(pdf))
    raw = "\n".join(page.extract_text() for page in reader.pages)
    return re.sub(r"\s+", " ", raw)  # \s also matches the no-break space


def test_pdf_contains_every_element_of_the_reference_invoice() -> None:
    pdf = render_invoice_pdf(reference_invoice())
    assert pdf.startswith(b"%PDF")
    text = text_of(pdf)
    for expected in (
        "FAKTURA",
        "Nr 1/10/2026",
        "Data wystawienia",
        "30.10.2026",
        "Data sprzedaży",
        "Jan Przykładowy",
        "ul. Przykładowa 1, 00-000 Miasto",
        "Acme Sp. z o.o.",
        "Przelew",
        "13.11.2026",
        "Bank Demo S.A.",
        "DEMOPLPP",
        "demo-account-1",
        "Rozwój oprogramowania",
        "Dyżury programistyczne",
        "21 120,00",
        "4 857,60",
        "25 977,60",
        "4 000,00",
        "920,00",
        "4 920,00",
        "25 120,00",
        "5 777,60",
        "30 897,60",
        "Razem do zapłaty",
        "Zapłacono: 0,00 zł",
        "trzydzieści tysięcy osiemset dziewięćdziesiąt siedem PLN 60/100",
        "do odbioru dokumentu",
        "do wystawienia dokumentu",
    ):
        assert expected in text, expected
    assert f"NIP {nip('123456321')}" in text
    assert f"NIP {nip('234567891')}" in text


def test_a_short_invoice_fits_on_one_page() -> None:
    assert len(PdfReader(BytesIO(render_invoice_pdf(reference_invoice()))).pages) == 1


def test_a_long_invoice_flows_onto_more_pages_with_page_numbers() -> None:
    pdf = render_invoice_pdf(reference_invoice(extra_lines=70))
    reader = PdfReader(BytesIO(pdf))
    assert len(reader.pages) >= 2
    text = text_of(pdf)
    assert "Strona 1" in text
    assert "Strona 2" in text
    assert "Pozycja dodatkowa 69" in text
    assert text.count("Lp.") >= 2  # the table header repeats on every page


def test_ksef_number_is_printed_and_qr_is_optional() -> None:
    ksef = "KSEF-DEMO-0001"
    with_number = render_invoice_pdf(reference_invoice(ksef=ksef))
    assert f"Nr KSeF: {ksef}" in text_of(with_number)
    assert "Nr KSeF" not in text_of(render_invoice_pdf(reference_invoice()))
    with_qr = render_invoice_pdf(
        reference_invoice(ksef=ksef), qr_payload="https://example.invalid/verify"
    )
    assert len(with_qr) > len(with_number)  # the QR code adds drawing operations


def test_text_is_escaped_and_polish_letters_survive() -> None:
    draft = reference_invoice()
    tricky = Contractor("A & B <Sp.> ąćęłńóśźż", nip("234567891"), "ul. Łąkowa 1")
    invoice = Invoice(
        tricky, draft.issue_date, draft.sale_date, 14, draft.lines, seller=seller()
    ).issue(InvoiceNumber(2, Period(2026, 10)))
    text = text_of(render_invoice_pdf(invoice))
    assert "A & B <Sp.> ąćęłńóśźż" in text
    assert "ul. Łąkowa 1" in text


def test_invoice_without_seller_data_still_renders() -> None:
    draft = reference_invoice()
    bare = Invoice(draft.contractor, draft.issue_date, draft.sale_date, 14, draft.lines).issue(
        InvoiceNumber(3, Period(2026, 10))
    )
    assert "brak danych" in text_of(render_invoice_pdf(bare))


def test_drafts_cannot_be_rendered() -> None:
    draft = Invoice(reference_invoice().contractor, date(2026, 10, 30), date(2026, 10, 30), 14, ())
    with pytest.raises(ValueError, match="issued"):
        render_invoice_pdf(draft)


def test_rendering_is_deterministic_in_content() -> None:
    first = text_of(render_invoice_pdf(reference_invoice()))
    second = text_of(render_invoice_pdf(reference_invoice()))
    assert first == second


# ---- route -------------------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def fixed_clock(client: TestClient) -> None:
    client.app.state.clock = lambda: datetime(2026, 12, 1, 10, 0, tzinfo=UTC)  # type: ignore[attr-defined]


def test_pdf_route_serves_the_issued_invoice(client: TestClient) -> None:
    setup_seller(client)
    add_contractor(client)
    client.post("/invoices", data=invoice_form(1, action="issue"))
    response = client.get("/invoices/1/pdf")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert 'filename="Faktura-1-12-2026.pdf"' in response.headers["content-disposition"]
    text = text_of(response.content)
    assert SELLER_FORM["name"] in text
    assert ACME["name"] in text
    assert "30 897,60" in text
    assert "/invoices/1/pdf" in client.get("/invoices/1").text


def test_pdf_route_rejects_drafts_and_unknown_invoices(client: TestClient) -> None:
    add_contractor(client)
    client.post("/invoices", data=invoice_form(1))
    draft = client.get("/invoices/1/pdf")
    assert draft.status_code == 409
    assert "Szkic" in draft.text
    assert client.get("/invoices/999/pdf").status_code == 404
