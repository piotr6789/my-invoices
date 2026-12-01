"""Business metrics read at scrape time and the Web Vitals beacon."""

from datetime import UTC, date, datetime

from fastapi.testclient import TestClient

from myinvoices.db.models import SyncRunRow, SyncStateRow
from myinvoices.db.repositories import CostRepository
from myinvoices.db.tax_repositories import BookingRepository
from myinvoices.domain.booking import BookingRevision
from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def scrape(client: TestClient) -> str:
    return client.get("/metrics").text


def test_a_fresh_install_exposes_zero_business_metrics(client: TestClient) -> None:
    text = scrape(client)
    assert "myinvoices_domain_metrics_up 1.0" in text
    assert "myinvoices_ksef_last_success_timestamp_seconds" not in text
    assert 'myinvoices_cost_invoices{booked="no"} 0.0' in text
    assert "myinvoices_booking_revisions_total 0.0" in text


def test_sync_state_runs_costs_and_revisions_are_reported(client: TestClient) -> None:
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        session.add(SyncStateRow(id=1, last_success_at=NOW, high_water_mark=None, last_error=None))
        started = NOW
        session.add(
            SyncRunRow(
                started_at=started,
                finished_at=datetime(2026, 12, 1, 10, 0, 5, tzinfo=UTC),
                status="error",
                trigger="manual",
            )
        )
        session.add(
            SyncRunRow(started_at=started, finished_at=started, status="ok", trigger="start")
        )
        cost = CostInvoice(
            "K1",
            "Dostawca",
            "FV/1",
            date(2026, 11, 5),
            Money.of("1", Currency.PLN),
            Money.of("0.23", Currency.PLN),
            acquired_on=date(2026, 11, 5),
        )
        CostRepository(session).add_if_new(cost, b"<x/>", NOW)
        BookingRepository(session).add(BookingRevision(Period(2026, 11), 1, NOW, (), (), (), "fp"))
        session.commit()
    text = scrape(client)
    assert "myinvoices_ksef_last_success_timestamp_seconds 1.7" in text
    assert 'myinvoices_ksef_sync_runs_total{status="ok"} 1.0' in text
    assert 'myinvoices_ksef_sync_runs_total{status="error"} 1.0' in text
    assert "myinvoices_ksef_last_sync_failed 0.0" in text  # the latest run (ok) is the second one
    assert 'myinvoices_cost_invoices{booked="no"} 1.0' in text
    assert "myinvoices_booking_revisions_total 1.0" in text


def test_no_personal_data_is_exposed_by_the_business_metrics(client: TestClient) -> None:
    text = scrape(client)
    assert "nip" not in text.lower().replace("myinvoices", "")


def test_domain_metrics_report_down_when_the_database_is_missing(client: TestClient) -> None:
    client.app.state.session_factory = None  # type: ignore[attr-defined]
    assert "myinvoices_domain_metrics_up 0.0" in scrape(client)


def test_domain_metrics_survive_a_failing_query(client: TestClient) -> None:
    def broken() -> object:
        raise RuntimeError("db gone")

    client.app.state.session_factory = broken  # type: ignore[attr-defined]
    assert "myinvoices_domain_metrics_up 0.0" in scrape(client)


def beacon(client: TestClient, body: str) -> int:
    return client.post("/vitals", content=body).status_code


def test_web_vitals_are_recorded_by_page_and_name(client: TestClient) -> None:
    assert beacon(client, '{"name":"lcp","value":1.2,"path":"/month"}') == 204
    assert beacon(client, '{"name":"CLS","value":0.02,"path":"/month"}') == 204
    assert beacon(client, '{"name":"inp","value":0.1,"path":"/invoices/17"}') == 204
    text = scrape(client)
    assert 'web_vitals_lcp_count{page="month"} 1.0' in text
    assert 'web_vitals_cls_count{page="month"} 1.0' in text
    assert 'web_vitals_inp_count{page="other"} 1.0' in text  # ids never become labels


def test_bad_beacons_are_rejected_without_side_effects(client: TestClient) -> None:
    assert beacon(client, "not json") == 400
    assert beacon(client, '{"name":"lcp"}') == 400
    assert beacon(client, '{"name":"nope","value":1,"path":"/"}') == 400
    assert beacon(client, '{"name":"lcp","value":-1,"path":"/"}') == 400
    assert beacon(client, '{"name":"lcp","value":1e9,"path":"/"}') == 400
    assert beacon(client, '{"name":"lcp","value":NaN,"path":"/"}') == 400
    assert beacon(client, "x" * 5000) == 413
    assert 'web_vitals_lcp_count{page="dashboard"}' not in scrape(client)


def test_pages_load_the_beacon_script(client: TestClient) -> None:
    assert "js/vitals.js" in client.get("/").text
