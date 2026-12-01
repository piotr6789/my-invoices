"""Browser tests against a real server on a free port, with its own empty database.

They need Chromium (``uv run playwright install chromium``) and are skipped when it is missing,
so the normal ``pytest`` run stays fast; CI runs them in a dedicated job.
"""

from __future__ import annotations

import socket
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

from myinvoices.config import Settings
from myinvoices.domain.contractor import Nip
from myinvoices.main import create_app


def valid_nip(first_nine: str) -> str:
    control = Nip.checksum_digit(first_nine)
    assert control is not None
    return f"{first_nine}{control}"


SELLER = {
    "name": "Jan Przykładowy",
    "nip": valid_nip("123456321"),
    "address": "ul. Przykładowa 1, 00-000 Miasto",
    "phone": "000000000",
    "bank_name": "Bank Demo S.A.",
    "swift": "DEMOPLPP",
    "bank_account": "demo-account-1",
    "payment_term_days": "14",
}
CONTRACTOR = {"name": "Acme Sp. z o.o.", "nip": valid_nip("234567891"), "address": "ul. Testowa 2"}


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture(scope="session")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    data: Path = tmp_path_factory.mktemp("e2e-data")
    settings = Settings(
        data_dir=data,
        log_json=False,
        log_level="WARNING",
        version="e2e",
        demo_latency_ms=0,
        ksef_sync_on_start=False,
    )
    port = _free_port()
    config = uvicorn.Config(
        create_app(settings), host="127.0.0.1", port=port, log_level="warning", lifespan="on"
    )
    instance = uvicorn.Server(config)
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        try:
            if httpx.get(f"{base}/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.1)
    else:
        raise RuntimeError("the test server did not start")
    # The one-off master data every month needs: seller profile and a saved contractor.
    assert httpx.post(f"{base}/settings", data=SELLER, follow_redirects=False).status_code == 303
    assert (
        httpx.post(f"{base}/contractors", data=CONTRACTOR, follow_redirects=False).status_code
        == 303
    )
    yield base
    instance.should_exit = True
    thread.join(timeout=10)


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        try:
            chromium = playwright.chromium.launch()
        except Exception as error:  # the browser binary is not installed
            pytest.skip(f"Chromium is not available: {error}")
        yield chromium
        chromium.close()


@pytest.fixture
def context(browser: Browser) -> Iterator[BrowserContext]:
    ctx = browser.new_context(viewport={"width": 1280, "height": 900}, locale="pl-PL")
    yield ctx
    ctx.close()


@pytest.fixture
def page(context: BrowserContext, server: str) -> Page:
    page = context.new_page()
    page.set_default_timeout(8000)
    page.goto(server)
    return page
