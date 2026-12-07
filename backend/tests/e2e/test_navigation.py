"""Switching pages is immediate: a skeleton first, the content when the server answers."""

import pytest
from playwright.sync_api import Page, Route, expect

pytestmark = pytest.mark.e2e

PAGES = ("/invoices", "/contractors", "/costs", "/month", "/reports", "/settings", "/")


def test_every_section_switches_at_once_and_shows_a_skeleton(page: Page, server: str) -> None:
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(server + "/")
    page.evaluate("window.sameDocument = true")
    held: list[Route] = []
    for path in PAGES:
        held.clear()
        page.route(server + path, lambda route: held.append(route))  # no answer yet
        page.locator(f'.sidebar .nav-link[href="{path}"]').click()
        expect(page).to_have_url(server + path)
        expect(page.locator("#page[aria-busy] .skeleton").first).to_be_visible()
        held[0].continue_()
        expect(page.locator("#page:not([aria-busy]) h1")).to_be_visible()
        expect(page.locator(f'.sidebar .nav-link[href="{path}"]')).to_have_attribute(
            "aria-current", "page"
        )
        page.unroute(server + path)
    assert page.evaluate("window.sameDocument") is True
    assert errors == []


def test_back_returns_and_widgets_work_after_switching(page: Page, server: str) -> None:
    page.goto(server + "/")
    page.locator('.sidebar .nav-link[href="/invoices"]').click()
    expect(page.locator("#page .select__button").first).to_be_visible()
    page.go_back()
    expect(page).to_have_url(server + "/")
    expect(page.locator("#page:not([aria-busy]) h1")).to_be_visible()
    page.go_forward()
    expect(page.locator("#page .select__button").first).to_be_visible()
