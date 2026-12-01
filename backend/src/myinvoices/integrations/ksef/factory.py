"""Choosing the KSeF client from configuration.

``fake`` (default) never leaves the process. ``test``, ``demo`` and ``prod`` build the HTTP client
and need both a token and the context NIP. The client is **read-only** unless sending is
explicitly enabled, and that is only possible on the TEST environment (synthetic data): asking for
it on DEMO or PRODUCTION is refused. Sending to PRODUCTION stays disabled until the owner decides
otherwise after the tax calculations are calibrated (CLAUDE.md, ADR-0004).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from myinvoices.integrations.ksef.client import KsefClient
from myinvoices.integrations.ksef.fake import FakeKsefClient
from myinvoices.integrations.ksef.http_client import BASE_URLS, HttpKsefClient


class KsefEnvironmentNotEnabledError(RuntimeError):
    """The configured KSeF environment cannot be used (unknown, or token/NIP missing)."""


def build_ksef_client(
    environment: str,
    clock: Callable[[], datetime],
    *,
    token: str | None = None,
    nip: str | None = None,
    allow_send: bool = False,
) -> KsefClient:
    if environment == "fake":
        return FakeKsefClient(clock)
    if environment not in BASE_URLS:
        raise KsefEnvironmentNotEnabledError(f"unknown KSeF environment {environment!r}")
    if not token or not nip:
        raise KsefEnvironmentNotEnabledError(
            f"KSeF environment {environment!r} needs MYINVOICES_KSEF_TOKEN and MYINVOICES_KSEF_NIP"
        )
    if allow_send and environment != "test":
        raise KsefEnvironmentNotEnabledError(
            f"sending is only allowed on the TEST environment, not on {environment!r}"
        )
    return HttpKsefClient(environment, nip, token, clock=clock, allow_send=allow_send)
