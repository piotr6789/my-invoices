"""End-to-end behavior of the real invoicing screens: settings, contractors, editor, issuing."""

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from myinvoices.domain.contractor import Nip

NBSP = "\N{NO-BREAK SPACE}"


def valid_nip(first_nine: str) -> str:
    control = Nip.checksum_digit(first_nine)
    assert control is not None
    return f"{first_nine}{control}"


SELLER_FORM = {
    "name": "Jan Przykładowy",
    "nip": valid_nip("123456321"),
    "address": "ul. Przykładowa 1, 00-000 Miasto",
    "phone": "000000000",
    "bank_name": "Bank Demo S.A.",
    "swift": "DEMOPLPP",
    "bank_account": "demo-account-1",
    "payment_term_days": "14",
}
ACME = {"name": "Acme Sp. z o.o.", "nip": valid_nip("234567891"), "address": "ul. Testowa 2"}
GLOBEX = {"name": "Globex S.A.", "nip": valid_nip("345678912"), "address": "ul. Inna 3"}


@pytest.fixture(autouse=True)
def fixed_clock(client: TestClient) -> None:
    client.app.state.clock = lambda: datetime(2026, 12, 1, 10, 0, tzinfo=UTC)  # type: ignore[attr-defined]


def invoice_form(
    contractor_id: int,
    *,
    hours: str = "176",
    rate: str = "120,00",
    action: str = "save",
    issue_date: str = "2026-12-01",
) -> dict[str, str]:
    return {
        "contractor_id": str(contractor_id),
        "issue_date": issue_date,
        "sale_date": issue_date,
        "term": "14",
        "action": action,
        "name_0": "Rozwój oprogramowania",
        "qty_0": hours,
        "unit_0": "godz.",
        "price_0": rate,
        "vat_0": "23%",
        "name_1": "Dyżury programistyczne",
        "qty_1": "1",
        "unit_1": "szt.",
        "price_1": "4 000,00",
        "vat_1": "23%",
    }


def setup_seller(client: TestClient) -> None:
    assert client.post("/settings", data=SELLER_FORM, follow_redirects=False).status_code == 303


def add_contractor(client: TestClient, data: dict[str, str] = ACME) -> None:
    assert client.post("/contractors", data=data, follow_redirects=False).status_code == 303


# ---- empty states and settings -----------------------------------------------------------------


def test_screens_have_helpful_empty_states(client: TestClient) -> None:
    assert "Brak kontrahentów" in client.get("/contractors").text
    assert "Brak faktur" in client.get("/invoices").text
    assert "Najpierw dodaj kontrahenta" in client.get("/invoices/new").text
    assert "Do uzupełnienia" in client.get("/settings").text


def test_settings_validation_keeps_input_and_lists_every_problem(client: TestClient) -> None:
    bad = SELLER_FORM | {"nip": "123", "bank_account": "", "name": "Zachowaj mnie"}
    response = client.post("/settings", data=bad)
    assert response.status_code == 400
    assert "NIP jest nieprawidłowy" in response.text
    assert "numer konta" in response.text
    assert 'value="Zachowaj mnie"' in response.text


def test_saving_settings_redirects_with_a_flash_toast(client: TestClient) -> None:
    response = client.post("/settings", data=SELLER_FORM, follow_redirects=False)
    assert response.headers["location"] == "/settings?flash=settings_saved"
    page = client.get("/settings?flash=settings_saved").text
    assert 'data-flash="Ustawienia zapisane"' in page
    assert "Uzupełnione" in page
    assert 'value="Jan Przykładowy"' in page
    assert "Ten ekran pokazuje dane przykładowe" not in page


def test_unknown_flash_keys_are_ignored(client: TestClient) -> None:
    assert "data-flash" not in client.get("/settings?flash=<script>").text


# ---- contractors -------------------------------------------------------------------------------


def test_contractor_crud_flow(client: TestClient) -> None:
    invalid = client.post("/contractors", data={"name": "", "nip": "1", "address": ""})
    assert invalid.status_code == 400
    assert "Podaj nazwę kontrahenta" in invalid.text

    add_contractor(client)
    assert "Acme Sp. z o.o." in client.get("/contractors").text
    duplicate = client.post("/contractors", data=ACME | {"name": "Inna"})
    assert duplicate.status_code == 400
    assert "już istnieje" in duplicate.text

    edit_page = client.get("/contractors/1/edit")
    assert 'value="Acme Sp. z o.o."' in edit_page.text
    updated = client.post(
        "/contractors/1", data=ACME | {"name": "Acme Nowa"}, follow_redirects=False
    )
    assert updated.status_code == 303
    assert "Acme Nowa" in client.get("/contractors").text
    assert client.post("/contractors/1", data=ACME | {"nip": "1"}).status_code == 400

    deleted = client.post("/contractors/1/delete", follow_redirects=False)
    assert deleted.headers["location"] == "/contractors?flash=contractor_deleted"
    assert client.get("/contractors/1/edit").status_code == 404


def test_contractor_with_invoices_cannot_be_deleted(client: TestClient) -> None:
    add_contractor(client)
    client.post("/invoices", data=invoice_form(1))
    response = client.post("/contractors/1/delete")
    assert response.status_code == 400
    assert "ma faktury" in response.text


# ---- editor ------------------------------------------------------------------------------------


def test_new_invoice_starts_from_a_blank_line_then_copies_last_month(client: TestClient) -> None:
    setup_seller(client)
    add_contractor(client)
    blank = client.get("/invoices/new?contractor=1").text
    assert 'value="Rozwój oprogramowania"' in blank
    assert 'name="name_1"' not in blank
    assert 'value="2026-12-01"' in blank

    client.post("/invoices", data=invoice_form(1, hours="168", issue_date="2026-11-30"))
    copied = client.get("/invoices/new?contractor=1").text
    assert 'value="Dyżury programistyczne"' in copied
    assert 'value="168"' in copied
    assert 'value="120,00"' in copied


def test_unknown_contractor_in_new_invoice_is_a_404(client: TestClient) -> None:
    response = client.get("/invoices/new?contractor=999")
    assert response.status_code == 404
    assert "Nie znaleziono kontrahenta" in response.text


def test_saving_a_draft_and_editing_it(client: TestClient) -> None:
    add_contractor(client)
    created = client.post("/invoices", data=invoice_form(1), follow_redirects=False)
    assert created.headers["location"] == "/invoices/1?flash=draft_saved"
    page = client.get("/invoices/1").text
    assert "Edycja faktury" in page
    assert 'value="176"' in page
    assert "Szkic" in page

    changed = client.post("/invoices/1", data=invoice_form(1, hours="100"), follow_redirects=False)
    assert changed.status_code == 303
    assert 'value="100"' in client.get("/invoices/1").text


def test_editor_reports_validation_problems_and_keeps_what_was_typed(client: TestClient) -> None:
    add_contractor(client)
    bad = invoice_form(1, hours="abc", rate="x") | {"issue_date": "not-a-date", "term": "-3"}
    response = client.post("/invoices", data=bad)
    assert response.status_code == 400
    for text in (
        "ilość musi być liczbą",
        "cena musi być liczbą",
        "poprawną datę",
        "Termin płatności",
    ):
        assert text in response.text
    assert 'value="abc"' in response.text
    assert "Brak faktur" in client.get("/invoices").text  # nothing was saved


def test_domain_validation_errors_are_shown_in_polish(client: TestClient) -> None:
    add_contractor(client)
    response = client.post("/invoices", data=invoice_form(1, hours="0"))
    assert response.status_code == 400
    assert "Pozycja 1: ilość musi być większa od zera" in response.text


def test_issuing_numbers_and_locks_the_invoice(client: TestClient) -> None:
    setup_seller(client)
    add_contractor(client)
    issued = client.post("/invoices", data=invoice_form(1, action="issue"), follow_redirects=False)
    assert issued.headers["location"] == "/invoices/1?flash=issued"

    detail = client.get("/invoices/1?flash=issued").text
    assert "Faktura 1/12/2026" in detail
    assert f"30{NBSP}897,60{NBSP}zł" in detail
    assert f"25{NBSP}120,00{NBSP}zł" in detail
    assert f"5{NBSP}777,60{NBSP}zł" in detail
    assert "trzydzieści tysięcy osiemset dziewięćdziesiąt siedem PLN 60/100" in detail
    assert "Jan Przykładowy" in detail
    assert "demo-account-1" in detail
    assert 'data-flash="Faktura wystawiona"' in detail

    second = client.post("/invoices", data=invoice_form(1, action="issue"), follow_redirects=False)
    assert second.headers["location"] == "/invoices/2?flash=issued"
    assert "Faktura 2/12/2026" in client.get("/invoices/2").text

    blocked = client.post("/invoices/1", data=invoice_form(1, hours="1"))
    assert blocked.status_code == 400
    assert "nie można zmieniać" in blocked.text
    assert client.post("/invoices/1/delete").status_code == 400


def test_issuing_without_seller_data_explains_what_to_do_and_saves_nothing(
    client: TestClient,
) -> None:
    add_contractor(client)
    response = client.post("/invoices", data=invoice_form(1, action="issue"))
    assert response.status_code == 400
    assert "dane sprzedawcy" in response.text
    assert "Brak faktur" in client.get("/invoices").text
    editor = client.get("/invoices/new?contractor=1").text
    assert "uzupełnij" in editor


def test_draft_can_be_deleted(client: TestClient) -> None:
    add_contractor(client)
    client.post("/invoices", data=invoice_form(1))
    response = client.post("/invoices/1/delete", follow_redirects=False)
    assert response.headers["location"] == "/invoices?flash=draft_deleted"
    assert client.get("/invoices/1").status_code == 404


def test_unknown_invoice_routes_return_404(client: TestClient) -> None:
    assert client.get("/invoices/999").status_code == 404
    assert client.post("/invoices/999", data=invoice_form(1)).status_code == 404
    assert client.post("/invoices/999/delete").status_code == 404


# ---- list and partials -------------------------------------------------------------------------


def test_list_filters_by_month_contractor_and_status(client: TestClient) -> None:
    setup_seller(client)
    add_contractor(client)
    add_contractor(client, GLOBEX)
    client.post("/invoices", data=invoice_form(1, action="issue", issue_date="2026-11-30"))
    client.post("/invoices", data=invoice_form(2, issue_date="2026-12-01"))

    everything = client.get("/invoices").text
    assert "1/11/2026" in everything
    assert "Szkic" in everything
    assert "listopad 2026" in everything  # month filter offers months that have invoices

    november = client.get("/partials/invoices?period=2026-11").text
    assert "1/11/2026" in november
    assert "Globex" not in november
    only_globex = client.get("/partials/invoices?contractor=2").text
    assert "Globex" in only_globex
    assert "Acme" not in only_globex
    drafts = client.get("/partials/invoices?status=draft").text
    assert "Globex" in drafts
    assert "1/11/2026" not in drafts
    assert "Brak faktur" in client.get("/partials/invoices?period=2027-01").text


def test_list_rejects_malformed_filters(client: TestClient) -> None:
    assert client.get("/invoices?period=nope").status_code == 422
    assert client.get("/partials/invoices?status=hacked").status_code == 422
    assert client.get("/invoices?contractor=abc").status_code == 422


def test_totals_partial_uses_the_domain_math_like_infakt(client: TestClient) -> None:
    form = {
        "name_0": "A", "qty_0": "1", "price_0": "10,10", "vat_0": "23%",
        "name_1": "B", "qty_1": "1", "price_1": "10,10", "vat_1": "23%",
    }  # fmt: skip
    html = client.post("/partials/invoice-totals", data=form).text
    assert "4,64" in html  # inFakt: 2 x 2,32, not 4,65
    assert "24,84" in html
    assert "20,20" in html


def test_totals_partial_skips_unfinished_rows(client: TestClient) -> None:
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


def test_database_unavailable_returns_503(client: TestClient) -> None:
    client.app.state.session_factory = None  # type: ignore[attr-defined]
    assert client.get("/invoices").status_code == 503


def test_line_income_tax_rate_is_saved_shown_and_copied_to_next_month(client: TestClient) -> None:
    add_contractor(client)
    data = invoice_form(1, issue_date="2026-11-30")
    data["rate_0"] = "8.5"
    client.post("/invoices", data=data)
    page = client.get("/invoices/1").text
    assert '<option value="8.5" selected>8,5%</option>' in page
    # the second line keeps the default: no statutory rate is selected there
    second = page.split('name="rate_1"')[1].split("</select>")[0]
    assert " selected" not in second
    copied = client.get("/invoices/new?contractor=1").text
    assert '<option value="8.5" selected>8,5%</option>' in copied


def test_unknown_income_tax_rate_is_rejected(client: TestClient) -> None:
    add_contractor(client)
    data = invoice_form(1)
    data["rate_0"] = "11"
    response = client.post("/invoices", data=data)
    assert response.status_code == 400
    assert "nieznana stawka ryczałtu" in response.text


def test_new_line_partial_offers_the_statutory_income_tax_rates(client: TestClient) -> None:
    html = client.get("/partials/invoice-line?n=2").text
    assert 'name="rate_2"' in html
    assert ">12%</option>" in html
    assert ">12,5%</option>" in html


def test_a_discount_line_with_a_negative_price_can_be_saved(client: TestClient) -> None:
    setup_seller(client)
    add_contractor(client)
    form = invoice_form(1)
    form |= {"name_2": "Inne", "qty_2": "1", "unit_2": "szt.", "price_2": "-239,00", "vat_2": "23%"}
    assert client.post("/invoices", data=form, follow_redirects=False).status_code == 303
    detail = client.get("/invoices/1").text
    assert "Inne" in detail
    compact = "".join(detail.split())  # also drops the non-breaking spaces of the amounts
    assert "24881,00" in compact  # 21 120 + 4 000 - 239
