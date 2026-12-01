"""Hardening: security headers on every response and no inline scripts in the markup."""

import re

import pytest
from fastapi.testclient import TestClient

PAGES = ["/", "/month", "/reports", "/invoices", "/costs", "/contractors", "/settings/taxes"]


@pytest.mark.parametrize("path", [*PAGES, "/health", "/static/css/base.css"])
def test_every_response_carries_the_security_headers(client: TestClient, path: str) -> None:
    headers = client.get(path).headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"


def test_scripts_are_restricted_to_this_origin(client: TestClient) -> None:
    policy = client.get("/").headers["content-security-policy"]
    script_src = next(p for p in policy.split("; ") if p.startswith("script-src"))
    assert script_src == "script-src 'self'"
    assert "default-src 'self'" in policy


@pytest.mark.parametrize("path", PAGES)
def test_pages_have_no_inline_scripts_or_handlers(client: TestClient, path: str) -> None:
    html = client.get(path).text
    assert not re.search(r"<script(?![^>]*\bsrc=)[^>]*>", html)
    assert not re.search(r"\son(click|load|error|submit|change)=", html)
