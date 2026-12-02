"""Tax settings screen: rates, accounts, ZUS schedule and per-seller deduction rules."""

import pytest
from fastapi.testclient import TestClient

BASE = "/settings/taxes"


def post(client: TestClient, path: str, data: dict[str, str]):  # type: ignore[no-untyped-def]
    return client.post(f"{BASE}{path}", data=data, follow_redirects=False)


def test_defaults_are_shown_on_a_fresh_install(client: TestClient) -> None:
    html = client.get(BASE).text
    assert "Podatki i składki" in html
    assert 'name="rate" value="12"' in html
    assert "Brak składek" in html
    assert "/settings/taxes" in client.get("/settings").text


def test_rates_are_saved_and_validated(client: TestClient) -> None:
    ok = post(client, "/rates", {"rate": "8,5", "deduction": "50 %"})
    assert ok.status_code == 303
    html = client.get(BASE).text
    assert 'value="8.5"' in html
    assert 'value="50"' in html
    bad = post(client, "/rates", {"rate": "abc", "deduction": "50"})
    assert bad.status_code == 400
    assert "Stawka ryczałtu: wpisz liczbę" in bad.text
    assert "między 0 a 100" in post(client, "/rates", {"rate": "12", "deduction": "101"}).text


def test_accounts_are_stored_and_can_be_cleared(client: TestClient) -> None:
    post(client, "/accounts", {"zus": " ACC  ZUS ", "income_tax": "ACC-TAX", "vat7": "ACC-VAT"})
    html = client.get(BASE).text
    assert 'value="ACC ZUS"' in html
    assert 'value="ACC-TAX"' in html
    post(client, "/accounts", {"zus": "", "income_tax": "", "vat7": ""})
    assert 'value="ACC' not in client.get(BASE).text
    too_long = post(client, "/accounts", {"zus": "9" * 61})
    assert too_long.status_code == 400


def squash(text: str) -> str:
    return text.replace(chr(0xA0), " ").replace(chr(0x202F), " ")


def test_zus_schedule_can_be_added_replaced_and_deleted(client: TestClient) -> None:
    form = {"month": "2026-10", "social": "400,10", "health": "800,20", "labor_fund": ""}
    assert post(client, "/zus", form).status_code == 303
    html = client.get(BASE).text
    assert "2026-10" in html
    assert "1 200,30" in squash(html)
    post(client, "/zus", form | {"social": "500"})
    assert "1 300,20" in squash(client.get(BASE).text)
    post(client, "/zus", form | {"month": "2027-01"})
    assert client.get(BASE).text.index("2027-01") < client.get(BASE).text.index("2026-10")
    assert post(client, "/zus/delete", {"month": "2027-01"}).status_code == 303
    assert (
        "2027-01" not in client.get(BASE).text.split("Dodaj lub zmień wpis")[0].split("<tbody>")[1]
    )


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"month": "x", "social": "1", "health": "1"}, "RRRR-MM"),
        ({"month": "2026-13", "social": "1", "health": "1"}, "RRRR-MM"),
        ({"month": "2026-10", "social": "-1", "health": "1"}, "ujemna"),
        ({"month": "2026-10", "social": "x", "health": "1"}, "wpisz liczbę"),
    ],
)
def test_zus_validation(client: TestClient, data: dict[str, str], message: str) -> None:
    response = post(client, "/zus", data)
    assert response.status_code == 400
    assert message in response.text


def test_zus_delete_rejects_a_bad_month(client: TestClient) -> None:
    assert post(client, "/zus/delete", {"month": "x"}).status_code == 400


def test_seller_deduction_rules(client: TestClient) -> None:
    ok = post(client, "/rules", {"seller_nip": "111 111 11 11", "percent": "50", "note": "paliwo"})
    assert ok.status_code == 303
    html = client.get(BASE).text
    assert "1111111111" in html
    assert "paliwo" in html
    assert post(client, "/rules", {"seller_nip": "123", "percent": "50"}).status_code == 400
    assert post(client, "/rules", {"seller_nip": "1111111111", "percent": "x"}).status_code == 400
    assert post(client, "/rules/delete", {"seller_nip": "1111111111"}).status_code == 303
    assert "paliwo" not in client.get(BASE).text


def test_paid_contributions_can_be_added_validated_and_removed(client: TestClient) -> None:
    page = client.get("/settings/taxes").text
    assert "Zapłacone składki ZUS" in page
    assert "Brak wpłat" in page

    bad = client.post(
        "/settings/taxes/payments", data={"paid_on": "17.12.2025", "social": "1", "health": "1"}
    )
    assert bad.status_code == 400
    assert "RRRR-MM-DD" in bad.text
    empty = client.post(
        "/settings/taxes/payments", data={"paid_on": "2026-12-17", "social": "", "health": ""}
    )
    assert empty.status_code == 400

    ok = client.post(
        "/settings/taxes/payments",
        data={"paid_on": "2026-12-17", "social": "420,86", "health": "830,58", "labor_fund": ""},
        follow_redirects=False,
    )
    assert ok.status_code == 303
    page = client.get("/settings/taxes").text
    assert "2026-12-17" in page
    assert "420,86" in page

    client.post("/settings/taxes/payments/delete", data={"payment_id": "1"})
    assert "Brak wpłat" in client.get("/settings/taxes").text


def test_dates_are_picked_with_the_calendar_not_typed(client: TestClient) -> None:
    html = client.get(BASE).text
    assert 'name="paid_on" type="text" data-picker="date"' in html
    assert 'name="month" type="text" data-picker="month"' in html
    assert "RRRR-MM-DD)" not in html  # the format hint is no longer in the label


def test_the_invoice_editor_uses_the_calendar_for_both_dates(client: TestClient) -> None:
    from tests.integration.test_invoicing_ui import add_contractor, setup_seller

    setup_seller(client)
    add_contractor(client)
    html = client.get("/invoices/new?contractor=1").text
    assert html.count('data-picker="date"') == 2
    assert 'type="date"' not in html
