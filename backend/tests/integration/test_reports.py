"""Reports on real data: figures, comparison, contractors, estimates and the CSV export."""

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from myinvoices.db.repositories import CostRepository
from myinvoices.db.tax_repositories import ZusRepository
from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.domain.tax import ZusEntry
from myinvoices.services.invoicing import InvoiceInput, InvoicingService, LineInput
from myinvoices.services.month import MonthService
from myinvoices.services.reports import ReportService
from myinvoices.services.settings import SettingsService
from tests.integration.test_month_service import SELLER, valid_nip

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
NOV = Period(2026, 11)


def clock() -> datetime:
    return NOW


def pln(value: str) -> Money:
    return Money.of(value, Currency.PLN)


@pytest.fixture
def data(db_session: Session) -> Session:
    settings = SettingsService(db_session, clock)
    settings.save_seller(**SELLER)
    acme = settings.add_contractor("Acme Sp. z o.o.", valid_nip("234567891"), "ul. 1").id
    globex = settings.add_contractor("Globex S.A.", valid_nip("345678912"), "ul. 2").id
    invoicing = InvoicingService(db_session, clock)

    def issue(contractor: int, day: date, lines: list[LineInput]) -> None:
        record = invoicing.create_draft(InvoiceInput(contractor, day, day, 14, tuple(lines)))
        invoicing.issue(record.id)

    def line(name: str, qty: str, unit: str, price: str) -> LineInput:
        return LineInput(name, Decimal(qty), unit, Decimal(price), "23%")

    issue(
        acme,
        date(2026, 11, 30),
        [line("Rozwój", "100", "godz.", "150"), line("Ryczałt", "1", "szt.", "3000")],
    )
    issue(globex, date(2026, 11, 30), [line("Konsulting", "10", "godz.", "200")])
    issue(acme, date(2025, 11, 30), [line("Rozwój", "50", "godz.", "100")])
    cost = CostInvoice(
        "K1",
        "Dostawca",
        "FV/1",
        date(2026, 11, 5),
        pln("1000.00"),
        pln("230.00"),
        acquired_on=date(2026, 11, 5),
        seller_nip="1111111111",
    )
    CostRepository(db_session).add_if_new(cost, b"<x/>", NOW)
    ZusRepository(db_session).save(ZusEntry(Period(2026, 1), pln("400"), pln("800"), pln("0")))
    return db_session


def test_a_month_is_summed_from_invoices_costs_and_the_preview(data: Session) -> None:
    m = ReportService(data, clock).month(NOV)
    assert m.revenue == pln("20000.00")  # 18 000 + 2 000
    assert m.costs_net == pln("1000.00")
    # 12% of (20 000 - 400 social - 50% of 800 health), both from the previous month's ZUS
    assert m.income_tax == pln("2304")
    assert m.zus == pln("1200")
    assert m.estimated
    assert m.profit == pln("15496.00")  # 20 000 - 1 000 - 0 VAT lost - 2 304 - 1 200


def test_non_deductible_vat_reduces_the_result(data: Session) -> None:
    MonthService(data, clock).set_cost_deduction("K1", Decimal(50))
    m = ReportService(data, clock).month(NOV)
    assert m.costs_total == pln("1115.00")  # 1 000 + 230 - 115
    assert m.profit == pln("15381.00")


def test_a_booked_month_is_no_longer_an_estimate(data: Session) -> None:
    service = MonthService(data, clock)
    service.complete(NOV)
    service.book(NOV)
    assert not ReportService(data, clock).month(NOV).estimated


def test_year_totals_comparison_and_contractors(data: Session) -> None:
    report = ReportService(data, clock).year(2026)
    assert len(report.months) == 12
    assert report.totals.revenue == pln("20000.00")
    assert report.previous is not None
    assert report.previous.revenue == pln("5000.00")
    names = [c.name for c in report.contractors]
    assert names == ["Acme Sp. z o.o.", "Globex S.A."]
    acme, globex = report.contractors
    assert acme.hours == Decimal(100)
    assert acme.hourly_rate == pln("150.00")
    assert acme.invoices == 1
    assert globex.hourly_rate == pln("200.00")
    assert ReportService(data, clock).year(2030).previous is None


def test_years_with_data_and_empty_contractor_rate(data: Session) -> None:
    assert ReportService(data, clock).years_with_data() == [2026, 2025]
    only_flat = ReportService(data, clock).contractors([Period(2026, 10)])
    assert only_flat == []


# ---- UI ----------------------------------------------------------------------------------------


@pytest.fixture
def seeded_client(client: TestClient) -> TestClient:
    client.app.state.clock = lambda: NOW  # type: ignore[attr-defined]
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        SettingsService(session, clock).save_seller(**SELLER)
        contractor = SettingsService(session, clock).add_contractor(
            "Acme Sp. z o.o.", valid_nip("234567891"), "ul. 1"
        )
        invoicing = InvoicingService(session, clock)
        draft = invoicing.create_draft(
            InvoiceInput(
                contractor.id,
                date(2026, 11, 30),
                date(2026, 11, 30),
                14,
                (LineInput("Rozwój", Decimal(10), "godz.", Decimal(100), "23%"),),
            )
        )
        invoicing.issue(draft.id)
        session.commit()
    return client


def test_year_report_page_shows_kpis_table_and_contractors(seeded_client: TestClient) -> None:
    html = seeded_client.get("/reports?year=2026").text
    assert "Raporty: 2026" in html
    assert "Przychód netto" in html
    assert "Acme Sp. z o.o." in html
    assert "szacunek" in html
    assert "Część miesięcy nie jest jeszcze zaksięgowana" in html
    assert 'href="/reports/export.csv?year=2026"' in html


def test_month_view_and_partial_keep_year_and_period(seeded_client: TestClient) -> None:
    html = seeded_client.get("/partials/reports?view=month&year=2026&period=2026-11").text
    assert "Podsumowanie miesiąca" in html
    assert "Acme Sp. z o.o." in html
    page = seeded_client.get("/reports?view=month&year=2026&period=2026-11").text
    assert "Raporty: Listopad 2026" in page
    assert "year=2026&amp;period=2026-11&amp;view=year" in page


def test_a_period_outside_the_year_is_snapped_to_it(seeded_client: TestClient) -> None:
    html = seeded_client.get("/reports?view=month&year=2025&period=2026-03").text
    assert "Raporty: Marzec 2025" in html


def test_previous_year_comparison_is_shown_as_a_delta(client: TestClient) -> None:
    client.app.state.clock = lambda: NOW  # type: ignore[attr-defined]
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        SettingsService(session, clock).save_seller(**SELLER)
        contractor = SettingsService(session, clock).add_contractor(
            "Acme Sp. z o.o.", valid_nip("234567891"), "ul. 1"
        )
        invoicing = InvoicingService(session, clock)
        for day, hours in ((date(2025, 11, 30), 10), (date(2026, 11, 30), 20)):
            draft = invoicing.create_draft(
                InvoiceInput(
                    contractor.id,
                    day,
                    day,
                    14,
                    (LineInput("Rozwój", Decimal(hours), "godz.", Decimal(100), "23%"),),
                )
            )
            invoicing.issue(draft.id)
        session.commit()
    html = client.get("/partials/reports?year=2026").text
    assert "+100" in html


def test_csv_export_has_a_bom_semicolons_and_a_totals_row(seeded_client: TestClient) -> None:
    response = seeded_client.get("/reports/export.csv?year=2026")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "raport-2026.csv" in response.headers["content-disposition"]
    text = response.content.decode("utf-8")
    assert text.startswith("﻿Miesiąc;Przychód netto")
    lines = text.strip().split("\r\n")
    assert len(lines) == 14  # header + 12 months + totals
    assert lines[11].startswith("2026-11;1000,00;")
    assert lines[-1].startswith("Razem;1000,00;")


def test_reports_validate_their_query(client: TestClient) -> None:
    assert client.get("/reports?year=1800").status_code == 422
    assert client.get("/reports?period=x").status_code == 422


def test_the_yearly_report_shows_the_health_contribution_threshold(client: TestClient) -> None:
    page = client.get("/reports?view=year&year=2026").text
    assert "Próg składki zdrowotnej" in page
    assert "drogi do II progu" in page  # an empty year starts in the first bracket
    assert 'role="progressbar"' in page


def test_years_without_bracket_rules_show_no_threshold_card(client: TestClient) -> None:
    assert "Próg składki zdrowotnej" not in client.get("/reports?view=year&year=2024").text
    assert "Próg składki zdrowotnej" not in client.get("/reports?view=month").text
