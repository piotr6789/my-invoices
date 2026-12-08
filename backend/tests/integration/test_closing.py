"""Is the month closed: the checklist from the data and the archive."""

from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient

from myinvoices.db.repositories import SyncRepository, SyncRun, SyncState
from tests.integration.test_invoicing_ui import add_contractor, invoice_form, setup_seller

PERIOD = {"period": "2026-12"}
JANUARY = datetime(2027, 1, 5, 9, 0, tzinfo=UTC)


def at(client: TestClient, moment: datetime) -> None:
    client.app.state.clock = lambda: moment  # type: ignore[attr-defined]


@pytest.fixture
def december(client: TestClient) -> TestClient:
    """An accepted December invoice, seen from early January with costs fetched since."""
    at(client, datetime(2026, 12, 31, 12, 0, tzinfo=UTC))
    setup_seller(client)
    add_contractor(client)
    form = invoice_form(1, action="issue", issue_date="2026-12-31")
    assert client.post("/invoices", data=form, follow_redirects=False).status_code == 303
    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    at(client, JANUARY)
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        SyncRepository(session).save_state(SyncState(last_success_at=JANUARY))
        session.commit()
    return client


def panel(client: TestClient) -> str:
    return client.get("/partials/month?period=2026-12").text


def upload(client: TestClient, kind: str) -> None:
    files = {"file": ("potwierdzenie.pdf", b"%PDF", "application/pdf")}
    client.post("/archive/upload", data=PERIOD | {"kind": kind}, files=files)


def finish(client: TestClient) -> None:
    client.post("/partials/month/complete", data=PERIOD)
    client.post("/partials/month/book", data=PERIOD)
    profile_missing = client.get("/jpk/v7m.xml?period=2026-12").status_code != 200
    if profile_missing:
        from tests.integration.test_jpk import PROFILE

        client.post("/jpk", data=PROFILE)
        assert client.get("/jpk/v7m.xml?period=2026-12").status_code == 200
    upload(client, "jpk_upo")
    upload(client, "dra")
    for kind in ("zus", "income_tax", "vat7"):
        client.post("/partials/month/paid", data=PERIOD | {"kind": kind, "value": "true"})


def test_a_fresh_month_lists_what_is_missing(december: TestClient) -> None:
    html = panel(december)
    assert 'data-closed="no"' in html
    assert "miesiąc nie jest zaksięgowany" in html
    assert "dodaj UPO pliku JPK_V7M" in html
    assert "dodaj potwierdzenie z ZUS" in html
    assert "koszty nie były pobrane" not in html


def test_the_month_closes_when_every_step_is_done(december: TestClient) -> None:
    finish(december)
    html = panel(december)
    assert 'data-closed="yes"' in html
    assert "Miesiąc rozliczony" in html
    assert "Miesiąc rozliczony" in december.get("/settings/guide?period=2026-12").text
    assert "Miesiąc rozliczony" in december.get("/archive?period=2026-12").text


def test_a_new_booking_asks_for_a_corrected_jpk(december: TestClient) -> None:
    finish(december)
    at(december, JANUARY.replace(day=9))
    from tests.integration.test_month_ui import add_cost

    add_cost(december, ksef="LATE")
    with december.app.state.session_factory() as session:  # type: ignore[attr-defined]
        from sqlalchemy import update

        from myinvoices.db.models import CostInvoiceRow

        session.execute(update(CostInvoiceRow).values(acquired_on=date(2026, 12, 30)))
        session.commit()
    assert "zaksięguj ponownie" in panel(december)
    december.post("/partials/month/book", data=PERIOD)
    assert "wyślij korektę JPK" in panel(december)


def test_unreadable_invoices_and_old_syncs_keep_the_month_open(december: TestClient) -> None:
    with december.app.state.session_factory() as session:  # type: ignore[attr-defined]
        repository = SyncRepository(session)
        repository.save_state(SyncState(last_success_at=datetime(2026, 12, 20, tzinfo=UTC)))
        repository.add_run(SyncRun(JANUARY, JANUARY, "ok", "manual", 1, 0, ("broken",)))
        session.commit()
    html = panel(december)
    assert "koszty nie były pobrane po zakończeniu miesiąca" in html
    assert "nie dała się odczytać" in html


def test_the_guide_points_at_the_unfinished_previous_month(december: TestClient) -> None:
    page = december.get("/settings/guide").text
    assert "styczeń 2027" in page
    assert "Miesiąc grudzień 2026 nie jest jeszcze zamknięty" in page
    finish(december)
    assert "nie jest jeszcze zamknięty" not in december.get("/settings/guide").text


@pytest.mark.parametrize("period", ["2026-11", "2027-06"])
def test_months_of_the_old_system_and_future_ones_have_no_checklist(
    december: TestClient, period: str
) -> None:
    assert "data-closed" not in december.get(f"/partials/month?period={period}").text
