"""The month-closing instructions."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient


def test_the_guide_shows_the_dates_of_the_chosen_month(client: TestClient) -> None:
    page = client.get("/settings/guide?period=2026-11").text
    assert "listopad 2026" in page
    assert "21.12.2026" in page  # the 20th is a Sunday
    assert "28.12.2026" in page  # the 25th is a holiday, then a weekend
    assert "okres 26M11" in page


def test_the_guide_is_reachable_from_settings_and_defaults_to_the_current_month(
    client: TestClient,
) -> None:
    client.app.state.clock = lambda: datetime(2027, 3, 4, 12, 0, tzinfo=UTC)  # type: ignore[attr-defined]
    assert 'href="/settings/guide"' in client.get("/settings").text
    assert "marzec 2027" in client.get("/settings/guide").text
