"""Behavior of the prototype screens and their htmx partials."""

import pytest
from fastapi.testclient import TestClient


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
