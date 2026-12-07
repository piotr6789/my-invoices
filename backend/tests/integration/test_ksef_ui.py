"""KSeF in the UI: sending an issued invoice (fake), cost invoices, Fetch button, start-up sync."""

import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from myinvoices.config import Settings
from myinvoices.integrations.ksef.client import KsefError
from myinvoices.integrations.ksef.factory import KsefEnvironmentNotEnabledError, build_ksef_client
from myinvoices.integrations.ksef.fake import FakeKsefClient
from myinvoices.main import create_app
from myinvoices.services.ksef_sync import SyncCoordinator
from tests.integration.test_invoicing_ui import add_contractor, invoice_form, setup_seller
from tests.unit.ksef_samples import purchase_invoice_xml

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def fixed_clock(client: TestClient) -> None:
    client.app.state.clock = lambda: NOW  # type: ignore[attr-defined]
    client.app.state.ksef_client._clock = lambda: NOW  # type: ignore[attr-defined]


def fake(client: TestClient) -> FakeKsefClient:
    instance = client.app.state.ksef_client  # type: ignore[attr-defined]
    assert isinstance(instance, FakeKsefClient)
    return instance


def issued_invoice(client: TestClient) -> None:
    setup_seller(client)
    add_contractor(client)
    client.post("/invoices", data=invoice_form(1, action="issue"))


def toast(response: object) -> str:
    """The toast message of an htmx response (the header is ASCII-escaped JSON)."""
    return str(json.loads(response.headers["hx-trigger"])["toast"])  # type: ignore[attr-defined]


def coordinator(client: TestClient) -> SyncCoordinator:
    instance = client.app.state.sync  # type: ignore[attr-defined]
    assert isinstance(instance, SyncCoordinator)
    return instance


# ---- sending -----------------------------------------------------------------------------------


def test_an_issued_invoice_is_sent_to_the_fake_ksef_and_accepted(client: TestClient) -> None:
    issued_invoice(client)
    detail = client.get("/invoices/1").text
    assert "Nie wysłano do KSeF" in detail
    assert "Wyślij do KSeF" in detail
    assert "nic nie jest wysyłane" in detail

    response = client.post("/invoices/1/ksef/send", data={"confirm": "yes"}, follow_redirects=False)
    assert response.headers["location"] == "/invoices/1?flash=ksef_sent"
    detail = client.get("/invoices/1?flash=ksef_sent").text
    assert "Przyjęta przez KSeF" in detail
    assert 'data-flash="Faktura wysłana do KSeF"' in detail
    assert "Wyślij do KSeF" not in detail
    ksef_number = client.app.state.ksef_client._submissions  # type: ignore[attr-defined]
    assert len(ksef_number) == 1
    number = next(iter(ksef_number.values())).ksef_number
    assert number in detail
    assert "Przyjęta przez KSeF" in client.get("/invoices").text


def test_the_ksef_number_is_printed_on_the_pdf_but_the_fake_adds_no_qr(client: TestClient) -> None:
    from io import BytesIO

    from pypdf import PdfReader

    issued_invoice(client)
    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    pdf = client.get("/invoices/1/pdf")
    assert pdf.status_code == 200
    text = " ".join(p.extract_text() for p in PdfReader(BytesIO(pdf.content)).pages)
    assert "Nr KSeF:" in text


def test_sending_twice_is_refused_and_a_pending_invoice_is_polled_not_resent(
    client: TestClient,
) -> None:
    issued_invoice(client)
    fake(client)._pending_polls = 1
    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    pending = client.get("/invoices/1").text
    assert "KSeF: przetwarzanie" in pending
    assert "Sprawdź status" in pending
    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})  # does not submit again
    assert len(fake(client)._submissions) == 1
    client.post("/invoices/1/ksef/refresh")
    assert "Przyjęta przez KSeF" in client.get("/invoices/1").text
    again = client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    assert again.status_code == 400
    assert "już przyjęta" in again.text


def test_a_rejected_invoice_shows_the_reason_and_can_be_sent_again(client: TestClient) -> None:
    issued_invoice(client)
    # make the fake treat the first submission as a duplicate of an earlier one
    fake(client)._seen.add(("x", "VAT", "x"))
    original = fake(client).submit_invoice
    calls = {"n": 0}

    def rejecting_then_normal(xml: bytes) -> str:
        calls["n"] += 1
        return original(b"<broken/>" if calls["n"] == 1 else xml)

    fake(client).submit_invoice = rejecting_then_normal  # type: ignore[method-assign]
    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    detail = client.get("/invoices/1").text
    assert "Odrzucona przez KSeF" in detail
    assert "Powód odrzucenia" in detail
    assert "Wyślij ponownie do KSeF" in detail
    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    assert "Przyjęta przez KSeF" in client.get("/invoices/1").text


def test_ksef_downtime_is_reported_and_the_invoice_stays_unsent(client: TestClient) -> None:
    issued_invoice(client)
    fake(client).unavailable = True
    response = client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    assert response.status_code == 400
    assert "KSeF niedostępny" in response.text
    fake(client).unavailable = False
    assert "Nie wysłano do KSeF" in client.get("/invoices/1").text
    assert client.post("/invoices/1/ksef/refresh").status_code == 400  # nothing sent yet


def test_unknown_invoices_and_drafts_cannot_be_sent(client: TestClient) -> None:
    assert client.post("/invoices/999/ksef/send", data={"confirm": "yes"}).status_code == 404
    assert client.post("/invoices/999/ksef/refresh").status_code == 404
    add_contractor(client)
    client.post("/invoices", data=invoice_form(1))
    assert client.post("/invoices/1/ksef/send", data={"confirm": "yes"}).status_code == 400


def test_a_real_environment_is_not_available_in_this_build(tmp_path: Path) -> None:
    with pytest.raises(KsefEnvironmentNotEnabledError, match="needs"):
        build_ksef_client("prod", lambda: NOW)
    settings = Settings(data_dir=tmp_path, ksef_env="prod", ksef_sync_on_start=False)
    with TestClient(create_app(settings)) as prod_client:
        assert prod_client.app.state.ksef_client is None  # type: ignore[attr-defined]
        assert 'hx-post="/partials/costs/fetch"' not in prod_client.get("/costs").text
        assert "KSeF wyłączony" in prod_client.get("/costs").text
        response = prod_client.post("/partials/costs/fetch")
        assert "nie jest dostępny" in toast(response)


# ---- costs -------------------------------------------------------------------------------------


def test_the_costs_screen_is_empty_before_the_first_fetch(client: TestClient) -> None:
    page = client.get("/costs").text
    assert "Brak faktur kosztowych" in page
    assert 'hx-post="/partials/costs/fetch"' in page
    assert "Jeszcze nie synchronizowano" in page


def test_the_fetch_button_imports_new_invoices_and_toasts(client: TestClient) -> None:
    fake(client).deliver(
        purchase_invoice_xml(number="FV/1", sale="2026-11-30", issue_date="2026-11-30"), NOW
    )
    response = client.post("/partials/costs/fetch")
    assert response.status_code == 200
    assert "Dostawca Demo S.A." in response.text
    assert 'class="row-new"' in response.text
    assert "FV/2026" not in response.text  # sanity: the number shown is the one delivered
    assert "FV/1" in response.text
    assert "1 nową fakturę" in toast(response)

    again = client.post("/partials/costs/fetch")
    assert 'class="row-new"' not in again.text
    assert "Brak nowych faktur" in toast(again)
    assert "Ostatnia synchronizacja" in client.get("/costs").text


def test_the_receipt_date_not_the_issue_date_is_shown_and_used(client: TestClient) -> None:
    fake(client).deliver(
        purchase_invoice_xml(number="FV/LATE", issue_date="2026-11-30", sale=None),
        datetime(2026, 12, 2, 9, tzinfo=UTC),
    )
    client.post("/partials/costs/fetch")
    page = client.get("/costs").text
    assert "02.12.2026" in page
    assert "wystawiona 30.11.2026" in page


def test_costs_can_be_filtered_to_those_not_yet_included_in_booking(client: TestClient) -> None:
    fake(client).deliver(purchase_invoice_xml(number="FV/1"), NOW)
    client.post("/partials/costs/fetch")
    assert "FV/1" in client.get("/partials/costs?filter=open").text
    assert "Nieuwzględniona" in client.get("/costs").text
    assert client.get("/costs?filter=bad").status_code == 422


def test_a_sync_in_progress_refuses_a_second_one_with_a_message(client: TestClient) -> None:
    coordinator(client)._lock.acquire()
    try:
        response = client.post("/partials/costs/fetch")
        assert "już trwa" in toast(response)
        status = client.get("/partials/sync-status").text
        assert "Ostatnia synchronizacja" not in status
    finally:
        coordinator(client)._lock.release()


def test_a_ksef_outage_shows_an_error_chip_and_a_toast(client: TestClient) -> None:
    fake(client).unavailable = True
    response = client.post("/partials/costs/fetch")
    assert "niedostępny" in toast(response)
    assert "Błąd synchronizacji" in client.get("/partials/sync-status").text


def test_the_status_chip_polls_while_running(client: TestClient) -> None:
    coordinator(client).running = True
    chip = client.get("/partials/sync-status").text
    assert "Synchronizacja z KSeF" in chip
    assert 'hx-trigger="every 2s"' in chip
    coordinator(client).running = False
    assert "every 2s" not in client.get("/partials/sync-status").text


# ---- start-up synchronization and demo inbox ---------------------------------------------------


def wait_for(condition, timeout: float = 5.0) -> bool:  # type: ignore[no-untyped-def]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


def test_the_app_fetches_from_ksef_once_at_start(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, ksef_sync_on_start=True, demo_latency_ms=0)
    app = create_app(settings)
    app.state.ksef_client.deliver(purchase_invoice_xml(number="AT-START"), NOW - timedelta(days=1))
    with TestClient(app) as started:
        assert wait_for(lambda: started.app.state.sync.last_result is not None)
        result = started.app.state.sync.last_result
        assert (result.ok, result.new, result.trigger) == (True, 1, "start")
        assert "AT-START" in started.get("/costs").text


def test_demo_mode_fills_the_costs_from_the_fake_ksef_and_a_late_invoice_arrives_later(
    tmp_path: Path,
) -> None:
    settings = Settings(data_dir=tmp_path, demo_mode=True, env="dev", demo_latency_ms=0)
    with TestClient(create_app(settings)) as demo:
        assert wait_for(lambda: demo.app.state.sync.last_result is not None)
        first = demo.app.state.sync.last_result
        assert first.new == 33  # three invoices for each of the 11 months
        page = demo.get("/costs").text
        assert "Telekom Demo S.A." in page
        assert "Szkolenia Demo" not in page
        second = demo.post("/partials/costs/fetch")  # the late invoice arrives on the second fetch
        assert "Szkolenia Demo Sp. z o.o." in second.text
        assert "1 nową fakturę" in toast(second)


def test_a_stale_successful_sync_shows_a_warning_chip(client: TestClient) -> None:
    from myinvoices.db.models import SyncStateRow

    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        session.add(
            SyncStateRow(id=1, last_success_at=NOW - timedelta(days=4), high_water_mark=None)
        )
        session.commit()
    assert "Brak udanej synchronizacji od 4 dni" in client.get("/partials/sync-status").text


def _fetch_one(client: TestClient, number: str = "FV/1") -> str:
    ksef = fake(client).deliver(purchase_invoice_xml(number=number), NOW)
    client.post("/partials/costs/fetch")
    return ksef


def test_an_invoice_can_be_switched_out_of_the_tax_calculation_and_back(client: TestClient) -> None:
    ksef = _fetch_one(client)
    assert "100% VAT" in client.get("/costs").text

    off = client.post("/partials/costs/include", data={"ksef_number": ksef})
    assert "nie rozliczana" in off.text
    assert "nie będzie rozliczana" in toast(off)

    on = client.post("/partials/costs/include", data={"ksef_number": ksef, "included": "on"})
    assert "100% VAT" in on.text
    assert "nie rozliczana" not in on.text


def test_excluding_a_seller_applies_to_later_invoices_and_can_be_overridden(
    client: TestClient,
) -> None:
    first = _fetch_one(client, "FV/1")
    response = client.post("/partials/costs/exclude-seller", data={"ksef_number": first})
    assert "nie rozliczana" in response.text
    assert "zapisana" in toast(response)

    second = _fetch_one(client, "FV/2")
    page = client.get("/costs").text
    assert page.count("nie rozliczana") == 2  # the new invoice follows the seller rule

    back = client.post("/partials/costs/include", data={"ksef_number": second, "included": "on"})
    assert back.text.count("nie rozliczana") == 1  # forced on despite the 0% rule
    assert "100% VAT" in back.text


def test_switching_an_unknown_invoice_is_a_toast_not_an_error(client: TestClient) -> None:
    response = client.post("/partials/costs/include", data={"ksef_number": "nope"})
    assert response.status_code == 200
    assert "Nie znaleziono" in toast(response)


def test_an_unreadable_invoice_is_announced_clearly(client: TestClient) -> None:
    good = fake(client).deliver(purchase_invoice_xml(number="GOOD"), NOW - timedelta(days=2))
    bad = fake(client).deliver(purchase_invoice_xml(number="BAD"), NOW - timedelta(days=1))
    inbox = fake(client)._inbox
    inbox[1] = type(inbox[1])(bad, inbox[1].storage_time, b"<not-an-invoice/>")
    response = client.post("/partials/costs/fetch")
    assert "Nie udało się sparsować faktur z KSeF: 1" in toast(response)
    page = client.get("/costs").text
    assert "Nie udało się sparsować faktur: 1" in page
    assert bad in page
    assert good not in page.split("Nie udało się sparsować faktur")[1].split("Faktury kosztowe")[0]
    assert "Nie sparsowano faktur: 1" in page


def test_an_imported_historical_invoice_is_never_sent_to_ksef(client: TestClient) -> None:
    issued_invoice(client)
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        from myinvoices.db.repositories import InvoiceRepository

        InvoiceRepository(session).set_ksef_state(1, state="imported")
        session.commit()
    detail = client.get("/invoices/1").text
    assert "Zaimportowana" in detail
    assert "Wyślij do KSeF" not in detail
    refused = client.post("/invoices/1/ksef/send", data={"confirm": "yes"}, follow_redirects=False)
    assert refused.status_code == 400
    assert "historyczna" in refused.text
    assert fake(client)._submissions == {}  # nothing reached the (fake) KSeF


def test_nothing_is_sent_without_the_confirmation(client: TestClient) -> None:
    issued_invoice(client)
    page = client.get("/invoices/1/ksef/confirm").text
    assert "Sprawdź przed wysłaniem" in page
    unconfirmed = client.post("/invoices/1/ksef/send", follow_redirects=False)
    assert unconfirmed.headers["location"] == "/invoices/1/ksef/confirm"
    assert fake(client)._submissions == {}
    assert client.get("/invoices/999/ksef/confirm").status_code == 404

    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    done = client.get("/invoices/1/ksef/confirm", follow_redirects=False)
    assert done.headers["location"] == "/invoices/1"


def test_a_failed_status_check_still_remembers_the_submission(client: TestClient) -> None:
    issued_invoice(client)

    def broken(reference: str) -> None:
        raise KsefError("no status")

    fake(client).get_submission_status = broken  # type: ignore[method-assign,assignment]
    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})
    client.post("/invoices/1/ksef/send", data={"confirm": "yes"})  # must not submit again
    assert len(fake(client)._submissions) == 1
    assert "Sprawdź status" in client.get("/invoices/1").text
