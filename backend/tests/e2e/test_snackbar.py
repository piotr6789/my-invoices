"""The outcome of an action is shown in a coloured snackbar."""

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e


def test_saving_keeps_the_values_and_reports_success_or_warning(page: Page, server: str) -> None:
    page.goto(server + "/settings/taxes")
    page.fill("#acc-zus", "PL00 1111")
    page.get_by_role("button", name="Zapisz rachunki").click()
    expect(page.locator(".toast--warning")).to_be_visible()
    expect(page.locator("#acc-zus")).to_have_value("PL00 1111")
    page.fill("#acc-tax", "PL00 2222")
    page.fill("#acc-vat", "PL00 3333")
    page.get_by_role("button", name="Zapisz rachunki").click()
    expect(page.locator(".toast--success")).to_be_visible()
    expect(page.locator("#acc-vat")).to_have_value("PL00 3333")


def test_a_refused_download_is_an_error_snackbar_not_a_file(page: Page, server: str) -> None:
    page.goto(server + "/jpk?period=2020-01")
    page.get_by_role("link", name="Pobierz JPK_V7M").click()
    expect(page.locator(".toast--error")).to_contain_text("od lutego 2026")


def test_a_download_still_saves_the_file_and_says_so(page: Page, server: str) -> None:
    page.goto(server + "/reports")
    with page.expect_download() as download:
        page.get_by_role("link", name="Raport CSV").click()
    assert download.value.suggested_filename.endswith(".csv")
    expect(page.locator(".toast--success")).to_contain_text("Plik pobrany")
