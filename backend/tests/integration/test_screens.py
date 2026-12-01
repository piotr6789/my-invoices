"""Behavior of the prototype screens and their htmx partials."""

import json

import pytest
from fastapi.testclient import TestClient

from myinvoices.web import prototype_data as proto


def test_dashboard_shows_kpis_chart_deadlines_and_recent_invoices(client: TestClient) -> None:
    html = client.get("/").text
    assert "Przychód netto" in html
    assert "Do zapłaty za listopad" in html
    assert html.count('class="card deadline"') == 3
    assert "VAT-7" in html
    assert 'role="img"' in html


@pytest.mark.parametrize("period", ["3M", "6M", "12M"])
def test_dashboard_partial_matches_the_period(client: TestClient, period: str) -> None:
    response = client.get(f"/partials/dashboard?period={period}")
    assert response.status_code == 200
    view = proto.build_dashboard(period)
    from myinvoices.web.formatting import format_money

    assert format_money(view.revenue) in response.text
    assert response.text.count('class="bar') >= 1


def test_dashboard_segmented_control_targets_the_content_and_skeleton(client: TestClient) -> None:
    html = client.get("/").text
    assert 'hx-target="#dashboard-content"' in html
    assert 'hx-indicator="#dashboard"' in html
    assert 'class="stateful"' in html
    assert "state-skeleton" in html


def test_costs_fetch_brings_one_new_invoice_then_none_and_toasts(client: TestClient) -> None:
    before = client.get("/partials/costs?filter=open").text
    assert "Wszystko uwzględnione" in before

    first = client.post("/partials/costs/fetch")
    assert "FV/11/900" in first.text
    assert 'class="row-new"' in first.text
    assert json.loads(first.headers["hx-trigger"]) == {"toast": "Pobrano 1 nową fakturę z KSeF"}

    second = client.post("/partials/costs/fetch")
    assert 'class="row-new"' not in second.text
    assert json.loads(second.headers["hx-trigger"])["toast"] == "Brak nowych faktur w KSeF"

    assert "FV/11/900" in client.get("/partials/costs?filter=open").text


@pytest.mark.parametrize(
    ("state", "has_obligations", "button"),
    [
        ("open", False, "Wystaw fakturę"),
        ("complete", False, "Zaksięguj miesiąc"),
        ("booked", True, "Zaksięgowano (rewizja 1)"),
        ("stale", True, "Zaksięguj ponownie"),
    ],
)
def test_month_states(client: TestClient, state: str, has_obligations: bool, button: str) -> None:
    html = client.get(f"/partials/month?state={state}").text
    assert button in html
    assert ("Do zapłaty</h2>" in html) is has_obligations
    assert html.count('<li class="step"') == 3


def test_open_month_cannot_be_booked(client: TestClient) -> None:
    html = client.get("/partials/month?state=open").text
    assert "disabled" in html


def test_booked_month_lists_zus_ryczalt_and_vat7_with_accounts(client: TestClient) -> None:
    html = client.get("/partials/month?state=booked").text
    for title in ("ZUS", "Ryczałt", "VAT-7"):
        assert f"{title}:" in html
    assert html.count('class="copy-btn"') == 3
    assert "Próbne stawki" in html


def test_stale_month_shows_what_changes_after_rebooking(client: TestClient) -> None:
    html = client.get("/partials/month?state=stale").text
    assert "Co się zmieni po ponownym księgowaniu" in html
    assert html.count('class="diff-row"') == 3
    assert "Nowa faktura kosztowa" in html or "Pobrano nową fakturę kosztową" in html


@pytest.mark.parametrize("view", ["year", "month"])
def test_reports_partial_renders_both_views(client: TestClient, view: str) -> None:
    html = client.get(f"/partials/reports?view={view}").text
    assert "Na rękę" in html
    assert ("Razem" in html) is (view == "year")


def test_settings_states_the_ksef_mode(client: TestClient) -> None:
    html = client.get("/settings").text
    assert "<strong>fake</strong>" in html
