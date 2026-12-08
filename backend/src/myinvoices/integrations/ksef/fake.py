"""An in-memory KSeF that behaves like the real one where it matters for the app.

It validates submissions against the official schema and KSeF's technical rules, rejects duplicates
(seller NIP + invoice type + number, error 440 in the real system), assigns checksummed KSeF numbers
dated by the clock, can keep a submission pending for a number of polls, and delivers purchase
invoices from an inbox. Nothing leaves the process.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from lxml import etree

from myinvoices.integrations.ksef.client import (
    FetchResult,
    KsefError,
    ReceivedInvoice,
    SubmissionState,
    SubmissionStatus,
)
from myinvoices.integrations.ksef.fa3_parser import NAMESPACES
from myinvoices.integrations.ksef.ksef_number import crc8
from myinvoices.integrations.ksef.xsd import secure_parser, validate_fa3


@dataclass(slots=True)
class _Submission:
    reference: str
    state: SubmissionState
    ksef_number: str | None
    acquired_at: datetime | None
    reason: str | None
    polls_left: int


def _identify(xml: bytes) -> tuple[str, str, str]:
    """Seller NIP, invoice number and invoice type, read leniently (any currency)."""
    root = etree.fromstring(xml, parser=secure_parser())

    def text(path: str) -> str:
        node = root.find("/".join(f"{NAMESPACES[0]}{part}" for part in path.split("/")))
        return (node.text or "").strip() if node is not None else ""

    return (
        text("Podmiot1/DaneIdentyfikacyjne/NIP"),
        text("Fa/P_2"),
        text("Fa/RodzajFaktury") or "VAT",
    )


class FakeKsefClient:
    environment = "fake"

    def __init__(self, clock: Callable[[], datetime], *, pending_polls: int = 0) -> None:
        self._clock = clock
        self._pending_polls = pending_polls
        self._submissions: dict[str, _Submission] = {}
        self._seen: set[tuple[str, str, str]] = set()
        self._inbox: list[ReceivedInvoice] = []
        self._counter = 0
        self._fetches = 0
        self._scheduled: list[tuple[int, ReceivedInvoice]] = []
        self.unavailable = False  # tests flip this to simulate KSeF being down

    # -- helpers -------------------------------------------------------------------------------
    def _next_number(self, seller_nip: str, day: datetime) -> str:
        self._counter += 1
        data = f"{seller_nip}-{day:%Y%m%d}-{self._counter:012X}"
        return f"{data}-{crc8(data.encode()):02X}"

    def _check_available(self) -> None:
        if self.unavailable:
            raise KsefError("KSeF is unavailable (simulated)")

    # -- sending -------------------------------------------------------------------------------
    def submit_invoice(self, xml: bytes) -> str:
        self._check_available()
        reference = f"FAKE-REFERENCE-{len(self._submissions) + 1:020d}"
        problems = validate_fa3(xml)
        ksef_number: str | None = None
        acquired_at: datetime | None = None
        reason: str | None = None
        state = SubmissionState.PENDING if self._pending_polls else SubmissionState.ACCEPTED
        if problems:
            state, reason = SubmissionState.REJECTED, "; ".join(problems[:3])
        else:
            seller_nip, invoice_number, kind = _identify(xml)
            key = (seller_nip, kind, invoice_number)
            if key in self._seen:
                state, reason = SubmissionState.REJECTED, "440: duplicate invoice"
            else:
                self._seen.add(key)
                acquired_at = self._clock()
                ksef_number = self._next_number(seller_nip, acquired_at)
        self._submissions[reference] = _Submission(
            reference, state, ksef_number, acquired_at, reason, self._pending_polls
        )
        return reference

    def get_submission_status(self, reference: str) -> SubmissionStatus:
        self._check_available()
        submission = self._submissions.get(reference)
        if submission is None:
            raise KsefError(f"unknown reference number {reference}")
        if submission.state is SubmissionState.REJECTED:
            return SubmissionStatus(SubmissionState.REJECTED, reason=submission.reason)
        if submission.polls_left > 0:
            submission.polls_left -= 1
            return SubmissionStatus(SubmissionState.PENDING)
        return SubmissionStatus(
            SubmissionState.ACCEPTED,
            ksef_number=submission.ksef_number,
            acquired_at=submission.acquired_at,
            upo=b"<UPO source='fake'/>",
        )

    def get_upo(self, reference: str) -> bytes:
        self._check_available()
        submission = self._submissions.get(reference)
        if submission is None or submission.state is SubmissionState.REJECTED:
            raise KsefError("no UPO for this reference")
        return b"<UPO source='fake'/>"

    # -- receiving -----------------------------------------------------------------------------
    def deliver(self, xml: bytes, acquired_at: datetime | None = None) -> str:
        """Put a purchase invoice into the inbox as if a supplier sent it; returns its number."""
        moment = acquired_at or self._clock()
        number = self._next_number(_identify(xml)[0], moment)
        self._inbox.append(ReceivedInvoice(number, moment, xml))
        return number

    def deliver_after_fetches(self, xml: bytes, acquired_at: datetime, fetches: int) -> str:
        """Deliver an invoice only once ``fetches`` fetches happened (a supplier invoicing late)."""
        number = self._next_number(_identify(xml)[0], acquired_at)
        self._scheduled.append((fetches, ReceivedInvoice(number, acquired_at, xml)))
        return number

    def fetch_purchase_invoices(self, since: datetime | None) -> FetchResult:
        self._check_available()
        self._fetches += 1
        due = [item for item in self._scheduled if item[0] <= self._fetches]
        self._scheduled = [item for item in self._scheduled if item[0] > self._fetches]
        stored_now = self._clock()
        self._inbox.extend(
            ReceivedInvoice(i.ksef_number, i.acquired_at, i.xml, stored_at=stored_now)
            for _, i in due
        )
        invoices = sorted(
            (i for i in self._inbox if since is None or i.storage_time >= since),
            key=lambda i: i.storage_time,
        )
        return FetchResult(invoices, self._clock())
