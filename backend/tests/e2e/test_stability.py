"""No layout jank: cumulative layout shift stays under the 'good' threshold on every screen."""

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e

PAGES = ["/", "/invoices", "/costs", "/contractors", "/month", "/reports", "/settings"]
GOOD_CLS = 0.1

MEASURE = """
() => new Promise(resolve => {
  let total = 0;
  new PerformanceObserver(list => {
    for (const e of list.getEntries()) if (!e.hadRecentInput) total += e.value;
  }).observe({type: 'layout-shift', buffered: true});
  setTimeout(() => resolve(total), 1200);
})
"""


@pytest.mark.parametrize("path", PAGES)
def test_layout_does_not_jump_while_loading(page: Page, server: str, path: str) -> None:
    page.goto(f"{server}{path}")
    expect(page.locator("main")).to_be_visible()
    assert page.evaluate(MEASURE) <= GOOD_CLS


def test_htmx_content_swaps_do_not_leave_a_blocking_spinner(page: Page, server: str) -> None:
    page.goto(f"{server}/reports")
    page.get_by_role("button", name="Miesiąc").click()
    expect(page.locator("#reports-content")).to_be_visible()
    page.wait_for_load_state("networkidle")
    assert page.locator("#reports.htmx-request").count() == 0
