#!/usr/bin/env python3
"""Regenerate the README screenshots from the synthetic demo dataset (never real data).

Run from the backend folder:  uv run python ../scripts/screenshots.py
Needs Chromium:               uv run playwright install chromium
"""

from __future__ import annotations

import socket
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn
from playwright.sync_api import sync_playwright

from myinvoices.config import Settings
from myinvoices.main import create_app

OUT = Path(__file__).resolve().parents[1] / "docs" / "images"
SHOTS = [
    ("dashboard-dark", "/?theme=dark", False),
    ("dashboard-light", "/?theme=light", False),
    ("reports", "/reports?theme=dark", True),
    ("month", "/month?theme=dark", True),
    ("invoices", "/invoices?theme=light", False),
    ("costs", "/costs?theme=dark", False),
]


def main() -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    settings = Settings(
        data_dir=Path(tempfile.mkdtemp()),
        demo_mode=True,
        demo_latency_ms=0,
        ksef_sync_on_start=False,
        log_level="WARNING",
        log_json=False,
        version="demo",
    )
    server = uvicorn.Server(
        uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="warning")
    )
    threading.Thread(target=server.run, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            if httpx.get(f"{base}/health", timeout=1).status_code == 200:
                break
        except httpx.HTTPError:
            time.sleep(0.2)
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1360, "height": 860}, device_scale_factor=1)
        for name, path, full in SHOTS:
            page.goto(f"{base}{path}&motion=off")
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(400)
            page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)
            print("saved", name)
        browser.close()
    server.should_exit = True


if __name__ == "__main__":
    main()
