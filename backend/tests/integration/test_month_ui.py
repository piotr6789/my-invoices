"""The month screen on real data: closing, booking, re-booking, deductions, payments."""

import json
from datetime import UTC, date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from myinvoices.db.models import CostInvoiceRow
from myinvoices.db.repositories import CostRepository
from myinvoices.db.tax_repositories import PayeeAccountRepository
from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.domain.tax import ObligationKind
from myinvoices.services.month import MonthService
from myinvoices.web.formatting import format_money
from tests.integration.test_invoicing_ui import (
    add_contractor,
    invoice_form,
    setup_seller,
)

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
PERIOD = {"period": "2026-11"}


@pytest.fixture(autouse=True)
def fixed_clock(client: TestClient) -> None:
    client.app.state.clock = lambda: NOW  # type: ignore[attr-defined]


def toast(response: object) -> str:
    header = response.headers.get("HX-Trigger", "{}")  # type: ignore[attr-defined]
    return str(json.loads(header).get("toast", ""))


def issue_november(client: TestClient) -> None:
    setup_seller(client)
    add_contractor(client)
    form = invoice_form(1, action="issue", issue_date="2026-11-30")
    assert client.post("/invoices", data=form, follow_redirects=False).status_code == 303


def add_cost(client: TestClient, ksef: str = "K1", vat: str = "100.00") -> None:
    cost = CostInvoice(
        ksef,
        "Dostawca Demo",
        f"FV/{ksef}",
        date(2026, 11, 5),
        Money.of("500.00", Currency.PLN),
        Money.of(vat, Currency.PLN),
        acquired_on=date(2026, 11, 5),
        seller_nip="1111111111",
    )
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        CostRepository(session).add_if_new(cost, b"<x/>", NOW)
        session.commit()


def test_an_empty_month_explains_what_to_do(client: TestClient) -> None:
    html = client.get("/month?period=2026-11").text
    assert "Brak faktur w tym miesiącu" in html
    assert "Podatki jeszcze nie policzone" in html
    assert "disabled" in html


def test_month_page_defaults_to_the_latest_month_with_data(client: TestClient) -> None:
    issue_november(client)
    html = client.get("/month").text
    assert "Miesiąc: Listopad 2026" in html
    assert "Poprzedni miesiąc" in html


def test_a_bad_period_is_rejected(client: TestClient) -> None:
    assert client.get("/month?period=nope").status_code == 422


def test_the_full_ritual_through_the_ui(client: TestClient) -> None:
    issue_november(client)
    add_cost(client)

    html = client.get("/partials/month?period=2026-11").text
    assert "Oznacz jako kompletny" in html
    assert "Wstępnie:" in html  # preview before booking

    done = client.post("/partials/month/complete", data=PERIOD)
    assert toast(done) == "Miesiąc oznaczony jako kompletny"
    assert "Zaksięguj miesiąc" in done.text

    booked = client.post("/partials/month/book", data=PERIOD)
    assert toast(booked) == "Zaksięgowano (rewizja 1)"
    assert "Zaksięgowano (rewizja 1)" in booked.text
    for title in ("ZUS:", "Ryczałt:", "VAT-7:"):
        assert title in booked.text
    assert "Brak numeru konta" in booked.text
    assert "W księgowaniu" in booked.text

    again = client.post("/partials/month/book", data=PERIOD)
    assert "Nic się nie zmieniło" in toast(again)


def test_a_late_cost_invoice_shows_the_diff_and_rebooking_makes_revision_two(
    client: TestClient,
) -> None:
    issue_november(client)
    client.post("/partials/month/complete", data=PERIOD)
    client.post("/partials/month/book", data=PERIOD)
    add_cost(client, "LATE", "230.00")

    html = client.get("/partials/month?period=2026-11").text
    assert "Zaksięguj ponownie" in html
    assert "Co się zmieni po ponownym księgowaniu" in html
    assert 'class="diff-row"' in html
    assert "Nieuwzględniona" in html

    second = client.post("/partials/month/book", data=PERIOD)
    assert toast(second) == "Zaksięgowano (rewizja 2)"
    assert "Historia księgowań" in second.text
    assert second.text.count('<td class="cell-main">2</td>') == 1


def test_errors_are_shown_as_toasts_not_crashes(client: TestClient) -> None:
    response = client.post("/partials/month/complete", data=PERIOD)
    assert response.status_code == 200
    assert "nie ma jeszcze wystawionych" in toast(response)
    assert "kompletny" in toast(client.post("/partials/month/book", data=PERIOD))
    assert "zaksięguj" in toast(
        client.post("/partials/month/paid", data=PERIOD | {"kind": "zus", "value": "true"})
    )


def test_reopening_works_until_the_month_is_booked(client: TestClient) -> None:
    issue_november(client)
    client.post("/partials/month/complete", data=PERIOD)
    reopened = client.post("/partials/month/reopen", data=PERIOD)
    assert toast(reopened) == "Miesiąc ponownie otwarty"
    client.post("/partials/month/complete", data=PERIOD)
    client.post("/partials/month/book", data=PERIOD)
    assert "Zaksięgowanego" in toast(client.post("/partials/month/reopen", data=PERIOD))


def test_deduction_is_editable_and_validated(client: TestClient) -> None:
    issue_november(client)
    add_cost(client)
    ok = client.post(
        "/partials/month/deduction", data=PERIOD | {"ksef_number": "K1", "percent": "50%"}
    )
    assert toast(ok) == "Procent odliczenia VAT zapisany"
    assert 'value="50"' in ok.text
    assert "z faktury" in ok.text
    cleared = client.post(
        "/partials/month/deduction", data=PERIOD | {"ksef_number": "K1", "percent": ""}
    )
    assert "domyślne" in cleared.text
    bad = client.post(
        "/partials/month/deduction", data=PERIOD | {"ksef_number": "K1", "percent": "abc"}
    )
    assert "musi być liczbą" in toast(bad)
    high = client.post(
        "/partials/month/deduction", data=PERIOD | {"ksef_number": "K1", "percent": "150"}
    )
    assert "0 a 100" in toast(high)


def test_payment_markers_and_account_copy_button(client: TestClient) -> None:
    issue_november(client)
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        PayeeAccountRepository(session).set(ObligationKind.ZUS, "ACCOUNT-ZUS")
        session.commit()
    client.post("/partials/month/complete", data=PERIOD)
    booked = client.post("/partials/month/book", data=PERIOD)
    assert 'data-copy="ACCOUNT-ZUS"' in booked.text
    paid = client.post("/partials/month/paid", data=PERIOD | {"kind": "zus", "value": "true"})
    assert "Opłacone" in paid.text
    assert "Cofnij opłacenie" in paid.text
    undone = client.post("/partials/month/paid", data=PERIOD | {"kind": "zus"})
    assert "Cofnij opłacenie" not in undone.text


def test_the_sum_of_all_transfers_is_shown_and_shrinks_with_payments(client: TestClient) -> None:
    issue_november(client)
    client.post("/partials/month/complete", data=PERIOD)
    booked = client.post("/partials/month/book", data=PERIOD).text
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        service = MonthService(session, client.app.state.clock)  # type: ignore[attr-defined]
        overview = service.overview(Period(2026, 11))
    amounts = {v.obligation.kind: v.obligation.amount.amount for v in overview.obligations}
    assert overview.total_due.amount == sum(a for a in amounts.values() if a > 0)
    assert "Razem do przelania" in booked
    assert format_money(overview.total_due) in booked
    assert "0 z 3" in booked
    paid = client.post("/partials/month/paid", data=PERIOD | {"kind": "zus", "value": "true"}).text
    assert "1 z 3" in paid
    left = overview.total_due.amount - amounts[ObligationKind.ZUS]
    assert format_money(left, Currency.PLN) in paid


def test_deadline_strip_lists_unpaid_obligations_of_booked_months(client: TestClient) -> None:
    assert "Brak zaksięgowanych zobowiązań" in client.get("/partials/deadlines").text
    issue_november(client)
    client.post("/partials/month/complete", data=PERIOD)
    client.post("/partials/month/book", data=PERIOD)
    html = client.get("/partials/deadlines").text
    assert html.count('class="card deadline"') == 3
    assert "listopad 2026" in html
    assert 'href="/month?period=2026-11"' in html
    client.post("/partials/month/paid", data=PERIOD | {"kind": "zus", "value": "true"})
    assert client.get("/partials/deadlines").text.count('class="card deadline"') == 2


def test_a_vat_surplus_is_warned_about_not_silently_zeroed(client: TestClient) -> None:
    issue_november(client)
    add_cost(client, ksef="BIG", vat="100000.00")  # input VAT far above the invoice's output VAT
    html = client.get("/partials/month?period=2026-11").text
    assert "Nadwyżka VAT naliczonego nad należnym" in html
    assert "przeniesie ją na następny miesiąc" in html


def test_no_surplus_warning_in_a_normal_month(client: TestClient) -> None:
    issue_november(client)
    add_cost(client)
    assert "Nadwyżka VAT" not in client.get("/partials/month?period=2026-11").text


def test_a_cash_method_cost_is_flagged_but_counted_as_before(client: TestClient) -> None:
    issue_november(client)
    add_cost(client)
    assert "metoda kasowa" not in client.get("/partials/month?period=2026-11").text
    add_cost(client, ksef="CASH")
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        row = session.scalar(select(CostInvoiceRow).where(CostInvoiceRow.ksef_number == "CASH"))
        row.xml = b"<Faktura><Fa><Adnotacje><P_16>1</P_16></Adnotacje></Fa></Faktura>"
        session.commit()
    month = client.get("/partials/month?period=2026-11").text
    assert "metoda kasowa" in month
    assert "najwcześniej w miesiącu" in month
    assert "metoda kasowa" in client.get("/costs").text
