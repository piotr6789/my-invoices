"""The interface the app needs from KSeF, independent of any environment.

Implementations: ``FakeKsefClient`` (default; in memory) and, later and only on the owner's explicit
go-ahead, an HTTP client for the TEST/DEMO/PROD environments (ADR-0004).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Protocol


class KsefError(Exception):
    """A KSeF call failed (network, authentication, server rejection of the call itself)."""


class KsefRateLimitedError(KsefError):
    """HTTP 429: the caller must wait ``retry_after`` seconds before trying again."""

    def __init__(self, retry_after: int) -> None:
        super().__init__(f"KSeF rate limit reached; retry after {retry_after} s")
        self.retry_after = retry_after


class SubmissionState(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


@dataclass(frozen=True, slots=True)
class SubmissionStatus:
    """Where a submitted invoice stands. ``reason`` explains a rejection."""

    state: SubmissionState
    ksef_number: str | None = None
    acquired_at: datetime | None = None
    reason: str | None = None
    upo: bytes | None = None


@dataclass(frozen=True, slots=True)
class ReceivedInvoice:
    """A purchase invoice delivered by KSeF.

    ``acquired_at`` is when the KSeF number was assigned (the date of receipt, which decides the
    accounting month). ``stored_at`` is when KSeF stored it permanently; it drives incremental
    fetching and can be later than ``acquired_at`` (an invoice that appears after a sync already
    passed its receipt date). It defaults to ``acquired_at``.
    """

    ksef_number: str
    acquired_at: datetime
    xml: bytes
    stored_at: datetime | None = None

    @property
    def storage_time(self) -> datetime:
        return self.stored_at or self.acquired_at


@dataclass(frozen=True, slots=True)
class FetchResult:
    """Invoices received since a point in time plus the new high water mark.

    Everything with a permanent-storage date before ``high_water_mark`` is complete, so the next
    fetch starts there, inclusively; duplicates are removed by KSeF number (docs/04-ksef.md).
    """

    invoices: list[ReceivedInvoice] = field(default_factory=list)
    high_water_mark: datetime | None = None


class KsefClient(Protocol):
    environment: str

    def submit_invoice(self, xml: bytes) -> str:
        """Send an FA(3) document; returns a reference number to poll."""
        ...

    def get_submission_status(self, reference: str) -> SubmissionStatus: ...

    def get_upo(self, reference: str) -> bytes:
        """The official receipt (UPO, XML) of an accepted submission. Read-only."""
        ...

    def fetch_purchase_invoices(self, since: datetime | None) -> FetchResult:
        """Purchase invoices (we are the buyer) stored since ``since``, inclusive (all if None)."""
        ...
