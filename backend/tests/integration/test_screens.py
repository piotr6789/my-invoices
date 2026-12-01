"""Behavior of the prototype screens and their htmx partials."""

import pytest
from fastapi.testclient import TestClient

from myinvoices.web import prototype_data as proto


def test_dashboard_shows_kpis_chart_deadlines_and_recent_invoices(client: TestClient) -> None:
    html = client.get("/").text
    assert "Przychód netto" in html
    assert 'hx-get="/partials/deadlines"' in html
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


@pytest.mark.parametrize("view", ["year", "month"])
def test_reports_partial_renders_both_views(client: TestClient, view: str) -> None:
    html = client.get(f"/partials/reports?view={view}").text
    assert "Na rękę" in html
    assert ("Razem" in html) is (view == "year")


def test_settings_states_the_ksef_mode(client: TestClient) -> None:
    html = client.get("/settings").text
    assert "<strong>fake</strong>" in html
