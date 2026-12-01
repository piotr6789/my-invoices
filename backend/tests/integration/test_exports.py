"""Exports: report PDF and CSV of invoices and cost invoices."""

import io
from datetime import UTC, date, datetime

from fastapi.testclient import TestClient
from pypdf import PdfReader

from myinvoices.db.repositories import CostRepository
from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.money import Currency, Money

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def add_cost(client: TestClient, number: str, on: date) -> None:
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        cost = CostInvoice(
            f"KSEF-{number}",
            "Dostawca Sp. z o.o.",
            number,
            on,
            Money.of("100.00", Currency.PLN),
            Money.of("23.00", Currency.PLN),
            acquired_on=on,
            seller_nip="0000000000",
        )
        CostRepository(session).add_if_new(cost, b"<x/>", NOW)
        session.commit()


def test_report_pdf_is_a_valid_document_with_the_year(client: TestClient) -> None:
    response = client.get("/reports/export.pdf?year=2026")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert "raport-2026.pdf" in response.headers["content-disposition"]
    text = PdfReader(io.BytesIO(response.content)).pages[0].extract_text()
    assert "Raport roczny 2026" in text
    assert "Razem" in text


def test_cost_csv_lists_only_the_requested_year(client: TestClient) -> None:
    add_cost(client, "FV/1", date(2026, 3, 5))
    add_cost(client, "FV/2", date(2025, 3, 5))
    response = client.get("/export/costs.csv?year=2026")
    body = response.content.decode("utf-8-sig")
    assert "FV/1" in body
    assert "FV/2" not in body
    assert "123,00" in body
    assert body.startswith("Numer;")
    assert "faktury-kosztowe-2026.csv" in response.headers["content-disposition"]


def test_invoice_csv_has_a_header_even_without_data(client: TestClient) -> None:
    response = client.get("/export/invoices.csv?year=2026")
    assert response.status_code == 200
    lines = response.content.decode("utf-8-sig").strip().splitlines()
    assert lines[0].startswith("Numer;Data wystawienia")
    assert len(lines) == 1


def test_export_rejects_a_nonsense_year(client: TestClient) -> None:
    assert client.get("/export/invoices.csv?year=abc").status_code == 422
    assert client.get("/reports/export.pdf?year=1").status_code == 422


def test_exports_are_linked_from_the_reports_page(client: TestClient) -> None:
    html = client.get("/reports").text
    for link in ("/reports/export.pdf", "/export/invoices.csv", "/export/costs.csv"):
        assert link in html


def test_invoice_csv_lists_issued_invoices_of_the_year(client: TestClient) -> None:
    from tests.integration.test_month_ui import issue_november

    issue_november(client)
    body = client.get("/export/invoices.csv?year=2026").content.decode("utf-8-sig")
    lines = body.strip().splitlines()
    assert len(lines) == 2
    assert lines[1].startswith("1/11/2026;2026-11-30;")
    assert (
        len(client.get("/export/invoices.csv?year=2025").content.decode("utf-8-sig").splitlines())
        == 1
    )
