"""Choosing the KSeF client from configuration.

Only the fake exists today. Real environments are deliberately not wired: the owner wants nothing
sent to KSeF until the final project stage and an explicit go-ahead (CLAUDE.md, ADR-0004).
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from myinvoices.integrations.ksef.client import KsefClient
from myinvoices.integrations.ksef.fake import FakeKsefClient


class KsefEnvironmentNotEnabledError(RuntimeError):
    """The configured KSeF environment is not available in this build."""


def build_ksef_client(environment: str, clock: Callable[[], datetime]) -> KsefClient:
    if environment == "fake":
        return FakeKsefClient(clock)
    raise KsefEnvironmentNotEnabledError(
        f"KSeF environment {environment!r} is not enabled: only 'fake' exists until the final stage"
    )
