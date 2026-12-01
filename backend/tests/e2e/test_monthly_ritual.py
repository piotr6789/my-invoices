"""The owner's monthly ritual in a real browser: issue, complete, book, read the obligations."""

import re
from datetime import datetime

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e


def test_issue_complete_and_book_the_month(page: Page, server: str) -> None:
    today = datetime.now().astimezone().date()
    seen: list[str] = []
    page.on(
        "response",
        lambda r: (
            seen.append(f"{r.status} {r.url} {r.headers.get('hx-trigger', '')}")
            if "/partials/month" in r.url
            else None
        ),
    )
    page.goto(f"{server}/invoices/new")
    page.get_by_role("button", name="Dalej").click()
    page.locator("[name=name_0]").fill("Rozwój oprogramowania")
    page.locator("[name=qty_0]").fill("160")
    page.locator("[name=price_0]").fill("120,00")
    page.get_by_role("button", name="Wystaw fakturę").click()
    expect(page).to_have_url(re.compile(r"/invoices/1(\?|$)"))
    expect(page.get_by_text(f"1/{today.month:02d}/{today.year}").first).to_be_visible()

    page.goto(f"{server}/month")
    page.get_by_role("button", name="Oznacz jako kompletny").click()
    expect(page.get_by_role("button", name="Otwórz ponownie")).to_be_visible()
    page.wait_for_load_state("networkidle")
    page.get_by_role("button", name="Zaksięguj miesiąc").click()
    try:
        expect(
            page.locator("#month-content").get_by_text("Zaksięgowano (rewizja 1)")
        ).to_be_visible()
    except AssertionError as error:
        raise AssertionError(f"month requests: {seen}") from error
    for obligation in ("ZUS", "Ryczałt", "VAT-7"):
        expect(page.get_by_text(obligation).first).to_be_visible()


def test_dashboard_reports_and_costs_render_without_errors(page: Page, server: str) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on(
        "console",
        lambda message: errors.append(message.text) if message.type == "error" else None,
    )
    for path in ("/", "/invoices", "/costs", "/contractors", "/month", "/reports", "/settings"):
        page.goto(f"{server}{path}")
        expect(page.locator("main")).to_be_visible()
    assert errors == []


def test_the_report_exports_download(page: Page, server: str) -> None:
    page.goto(f"{server}/reports")
    with page.expect_download() as download:
        page.get_by_role("link", name="Raport PDF").click()
    assert download.value.suggested_filename.endswith(".pdf")
