"""Choosing the KSeF client from configuration.

``fake`` (default) never leaves the process. ``test``, ``demo`` and ``prod`` build the HTTP client
and need both a token and the context NIP; the client is **read-only**: sending is never enabled
here (the owner wants nothing sent to KSeF until the final stage, CLAUDE.md and ADR-0004).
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
) -> KsefClient:
    if environment == "fake":
        return FakeKsefClient(clock)
    if environment not in BASE_URLS:
        raise KsefEnvironmentNotEnabledError(f"unknown KSeF environment {environment!r}")
    if not token or not nip:
        raise KsefEnvironmentNotEnabledError(
            f"KSeF environment {environment!r} needs MYINVOICES_KSEF_TOKEN and MYINVOICES_KSEF_NIP"
        )
    return HttpKsefClient(environment, nip, token, clock=clock, allow_send=False)
