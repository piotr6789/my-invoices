"""The styled drop-down and the calendar replace the native popups and still submit real values."""

import re

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.e2e


def test_a_select_opens_a_rounded_list_and_filters_through_htmx(page: Page, server: str) -> None:
    page.goto(f"{server}/invoices")
    button = page.locator(".select__button").first
    button.click()
    popup = page.locator(".select__list").first
    expect(popup).to_be_visible()
    assert page.evaluate("el => getComputedStyle(el).borderRadius", popup.element_handle()) != "0px"
    page.locator(".select__option").nth(1).click()
    expect(popup).to_be_hidden()
    assert page.locator("select[name=period]").input_value() != ""


def test_the_keyboard_can_drive_a_select(page: Page, server: str) -> None:
    page.goto(f"{server}/invoices")
    button = page.locator(".select__button").nth(2)  # status
    button.focus()
    button.press("ArrowDown")
    button.press("ArrowDown")
    button.press("Enter")
    assert page.locator("select[name=status]").input_value() == "draft"


def test_a_date_is_picked_from_the_calendar_and_shown_in_polish_format(
    page: Page, server: str
) -> None:
    page.goto(f"{server}/settings/taxes")
    picker = page.locator("#p-date").locator("xpath=..")
    picker.locator(".picker__button").click()
    expect(picker.locator(".picker__popup")).to_be_visible()
    picker.locator(".picker__cell:not(.is-outside)", has_text=re.compile(r"^15$")).click()
    value = page.locator("#p-date").input_value()
    assert re.fullmatch(r"\d{4}-\d{2}-15", value)
    assert re.fullmatch(r"15\.\d{2}\.\d{4}", picker.locator(".picker__text").inner_text())
    expect(picker.locator(".picker__popup")).to_be_hidden()


def test_a_month_is_picked_from_the_month_grid(page: Page, server: str) -> None:
    page.goto(f"{server}/settings/taxes")
    picker = page.locator("#z-month").locator("xpath=..")
    picker.locator(".picker__button").click()
    picker.locator(".picker__cell--month", has_text="mar").click()
    assert re.fullmatch(r"\d{4}-03", page.locator("#z-month").input_value())


def test_escape_closes_the_calendar_without_changing_the_value(page: Page, server: str) -> None:
    page.goto(f"{server}/settings/taxes")
    picker = page.locator("#p-date").locator("xpath=..")
    picker.locator(".picker__button").click()
    page.keyboard.press("Escape")
    expect(picker.locator(".picker__popup")).to_be_hidden()
    assert page.locator("#p-date").input_value() == ""
