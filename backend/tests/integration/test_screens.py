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


@pytest.mark.parametrize("status", ["all", "draft", "sent", "paid"])
def test_invoice_filter_returns_only_matching_rows(client: TestClient, status: str) -> None:
    html = client.get(f"/partials/invoices?status={status}").text
    expected = len(proto.filter_invoices(status))
    if expected == 0:
        assert "Brak faktur" in html
    else:
        assert html.count("<tr>") - 1 == expected  # minus the header row


def test_new_invoice_form_has_prefilled_lines_and_live_totals_wiring(client: TestClient) -> None:
    html = client.get("/invoices/new").text
    assert 'name="name_0"' in html
    assert 'name="name_1"' in html
    assert 'hx-post="/partials/invoice-totals"' in html
    assert "Do zapłaty" in html


def test_invoice_totals_are_computed_from_the_form(client: TestClient) -> None:
    form = {
        "name_0": "Rozwój",
        "qty_0": "176",
        "price_0": "120,00",
        "vat_0": "23%",
        "name_1": "Dyżury",
        "qty_1": "1",
        "price_1": "4 000,00",
        "vat_1": "23%",
    }
    html = client.post("/partials/invoice-totals", data=form).text
    assert "25" + "\N{NO-BREAK SPACE}" + "120,00" in html  # net total
    assert "5" + "\N{NO-BREAK SPACE}" + "777,60" in html  # VAT 23%
    assert "30" + "\N{NO-BREAK SPACE}" + "897,60" in html  # gross


def test_invoice_totals_group_by_vat_rate_and_survive_garbage(client: TestClient) -> None:
    form = {
        "name_0": "A", "qty_0": "abc", "price_0": "", "vat_0": "23%",
        "name_1": "B", "qty_1": "2", "price_1": "100", "vat_1": "8%",
    }  # fmt: skip
    html = client.post("/partials/invoice-totals", data=form).text
    assert "VAT 8%" in html
    assert "16,00" in html


def test_new_line_partial_uses_the_requested_index(client: TestClient) -> None:
    html = client.get("/partials/invoice-line?n=7").text
    assert 'name="name_7"' in html
    assert client.get("/partials/invoice-line?n=999").status_code == 422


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


def test_editor_totals_match_infakt_for_fractional_line_vat(client: TestClient) -> None:
    form = {
        "name_0": "A", "qty_0": "1", "price_0": "10,10", "vat_0": "23%",
        "name_1": "B", "qty_1": "1", "price_1": "10,10", "vat_1": "23%",
    }  # fmt: skip
    html = client.post("/partials/invoice-totals", data=form).text
    assert "4,64" in html  # inFakt: 2 x 2,32, not 4,65
    assert "24,84" in html
    assert "20,20" in html
