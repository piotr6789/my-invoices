"""Accessibility, keyboard and motion checks in a real browser (axe-core + focused assertions)."""

import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e

PAGES = ["/", "/invoices", "/invoices/new", "/costs", "/contractors", "/month", "/reports",
         "/settings", "/settings/taxes", "/settings/guide", "/archive"]  # fmt: skip
SERIOUS = {"serious", "critical"}


@pytest.mark.parametrize("theme", ["dark", "light"])
@pytest.mark.parametrize("path", PAGES)
def test_no_serious_axe_violations(page: Page, server: str, path: str, theme: str) -> None:
    page.goto(f"{server}{path}?theme={theme}&motion=off")
    expect(page.locator("main")).to_be_visible()
    page.wait_for_load_state("networkidle")
    result = Axe().run(page)
    problems = [
        f"{v['id']}: {v['help']} ({len(v['nodes'])} nodes)"
        for v in result.response["violations"]
        if v["impact"] in SERIOUS
    ]
    assert problems == [], f"{path} [{theme}]"


def test_skip_link_is_the_first_tab_stop_and_reaches_the_content(page: Page, server: str) -> None:
    page.goto(f"{server}/")
    page.keyboard.press("Tab")
    focused = page.evaluate("document.activeElement.textContent")
    assert "Przejdź do treści" in focused
    page.keyboard.press("Enter")
    assert page.evaluate("location.hash") == "#main"


def test_focus_is_always_visible_when_tabbing(page: Page, server: str) -> None:
    page.goto(f"{server}/invoices/new")
    for _ in range(12):
        page.keyboard.press("Tab")
        outline = page.evaluate(
            "(() => { const s = getComputedStyle(document.activeElement);"
            " return s.outlineStyle !== 'none' || s.boxShadow !== 'none'; })()"
        )
        assert outline, "an element took focus without a visible focus indicator"


def test_reduced_motion_is_respected(browser, server: str) -> None:  # type: ignore[no-untyped-def]
    context = browser.new_context(reduced_motion="reduce")
    page = context.new_page()
    page.goto(f"{server}/")
    duration = page.evaluate(
        "Array.from(document.querySelectorAll('*')).map(e => getComputedStyle(e).animationDuration)"
        ".filter(d => d !== '0s' && parseFloat(d) > 0.05).length"
    )
    context.close()
    assert duration == 0
