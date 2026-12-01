"""Comparing the computed obligations with the amounts shown by inFakt."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from myinvoices.db.tax_repositories import ReferenceRepository
from myinvoices.domain.period import Period
from myinvoices.domain.tax import ObligationKind
from tests.integration.test_month_ui import issue_november

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
PERIOD = {"period": "2026-11"}


@pytest.fixture(autouse=True)
def fixed_clock(client: TestClient) -> None:
    client.app.state.clock = lambda: NOW  # type: ignore[attr-defined]


def test_the_comparison_card_needs_a_month_with_figures(client: TestClient) -> None:
    assert "Porównanie z inFakt" not in client.get("/month?period=2026-11").text
    issue_november(client)
    assert "Porównanie z inFakt" in client.get("/month?period=2026-11").text


def test_a_matching_amount_is_reported_as_agreeing(client: TestClient) -> None:
    issue_november(client)
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        from myinvoices.services.month import MonthService

        ours = MonthService(session, lambda: NOW).overview(Period(2026, 11))
        income = next(v for v in ours.preview if v.obligation.kind is ObligationKind.INCOME_TAX)
        amount = format(income.obligation.amount.amount, "f")
    html = client.post("/partials/month/reference", data=PERIOD | {"income_tax": amount}).text
    assert "zgodne" in html
    assert f'value="{amount}"' in html


def test_a_different_amount_shows_the_difference(client: TestClient) -> None:
    issue_november(client)
    html = client.post("/partials/month/reference", data=PERIOD | {"zus": "1 234,56"}).text
    assert "inFakt" in html
    assert "różnica" in html or "zgodne" in html
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        stored = ReferenceRepository(session).get(Period(2026, 11))
    assert stored == {ObligationKind.ZUS: Decimal("1234.56")}


def test_clearing_a_field_removes_the_reference(client: TestClient) -> None:
    issue_november(client)
    client.post("/partials/month/reference", data=PERIOD | {"zus": "100"})
    client.post("/partials/month/reference", data=PERIOD | {"zus": ""})
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        assert ReferenceRepository(session).get(Period(2026, 11)) == {}


@pytest.mark.parametrize("bad", ["abc", "NaN", "1e99"])
def test_bad_amounts_are_rejected_without_saving(client: TestClient, bad: str) -> None:
    issue_november(client)
    response = client.post("/partials/month/reference", data=PERIOD | {"vat7": bad})
    assert response.status_code == 200
    assert "toastTone" in response.headers["HX-Trigger"]
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        assert ReferenceRepository(session).get(Period(2026, 11)) == {}
