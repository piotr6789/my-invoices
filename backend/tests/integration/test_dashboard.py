"""The dashboard reads the real database: totals, the chart, recent invoices, the default period."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from myinvoices.domain.period import Period
from myinvoices.services.dashboard import DashboardService
from tests.integration.test_invoicing_ui import add_contractor, invoice_form, setup_seller

NOW = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fixed_clock(client: TestClient) -> None:
    client.app.state.clock = lambda: NOW  # type: ignore[attr-defined]


def issue(client: TestClient, issue_date: str) -> None:
    form = invoice_form(1, action="issue", issue_date=issue_date)
    assert client.post("/invoices", data=form, follow_redirects=False).status_code == 303


def plain(html: str) -> str:
    return "".join(html.replace("\xa0", "").split())


def test_an_empty_database_shows_no_sample_data(client: TestClient) -> None:
    html = client.get("/").text
    assert "Acme" not in html
    assert "Globex" not in html
    assert "dane przykładowe" not in html
    assert "Brak faktur" in html


def test_the_default_period_is_the_whole_year(client: TestClient) -> None:
    html = client.get("/").text
    assert 'aria-pressed="true"' in html or "is-active" in html or "checked" in html
    assert "period=12M" in html


def test_it_shows_the_real_invoices_and_the_yearly_revenue(client: TestClient) -> None:
    setup_seller(client)
    add_contractor(client)
    issue(client, "2026-11-30")
    html = client.get("/").text
    assert "1/11/2026" in html
    assert "Acme Sp. z o.o." in html  # the contractor created in this test, not sample data
    assert "25120,00zł" in plain(html)  # 176 h x 120 + 4 000
    assert "Wysłana do KSeF" not in html


@pytest.mark.parametrize("period", ["3M", "6M", "12M"])
def test_the_partial_follows_the_period(client: TestClient, period: str) -> None:
    setup_seller(client)
    add_contractor(client)
    issue(client, "2026-11-30")
    response = client.get(f"/partials/dashboard?period={period}")
    assert response.status_code == 200
    assert "25120,00zł" in plain(response.text)
    assert response.text.count('class="bar') >= 1


def revenue_kpi(html: str) -> str:
    text = plain(html)
    start = text.index("Przychódnetto")
    return text[start : start + 150]


def test_an_old_invoice_drops_out_of_the_short_windows(client: TestClient) -> None:
    setup_seller(client)
    add_contractor(client)
    issue(client, "2026-03-31")
    assert "25120,00zł" not in revenue_kpi(client.get("/partials/dashboard?period=3M").text)
    assert "25120,00zł" in revenue_kpi(client.get("/partials/dashboard?period=12M").text)


@pytest.mark.parametrize(
    ("key", "percent", "spans"),
    [
        ("3M", "0.00", ((2026, 9, 2026, 11), (2026, 6, 2026, 8))),
        ("12M", "100.00", ((2026, 1, 2026, 11), (2025, 1, 2025, 11))),
    ],
)
def test_a_month_not_invoiced_yet_does_not_lower_the_comparison(
    client: TestClient, key: str, percent: str, spans: tuple[tuple[int, int, int, int], ...]
) -> None:
    setup_seller(client)
    add_contractor(client)
    for day in ("2025-11-30", "2026-08-31", "2026-11-30"):  # nothing in December yet
        issue(client, day)
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        view = DashboardService(session, lambda: NOW).view(key, NOW.date())
    assert view.revenue_delta == Decimal(percent)
    assert view.compared == tuple((Period(a, b), Period(c, d)) for a, b, c, d in spans)
    assert 'class="muted">' in client.get(f"/partials/dashboard?period={key}").text
