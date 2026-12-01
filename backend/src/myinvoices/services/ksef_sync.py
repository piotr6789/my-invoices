"""Synchronizing purchase (cost) invoices from KSeF.

A run asks the client for invoices received since the stored high water mark, parses each one,
stores the new ones (idempotent by KSeF number) and records the run. One broken invoice never blocks
the others: it is reported as a problem and the high water mark stays before it, so it is retried on
the next run (for example after the parser learns a new variation). A KSeF outage is recorded as an
error run and reported, never raised into the UI.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy.orm import Session, sessionmaker

from myinvoices.db.repositories import CostRepository, SyncRepository, SyncRun, SyncState
from myinvoices.db.session import session_scope
from myinvoices.integrations.ksef.client import KsefClient, KsefError, KsefRateLimitedError
from myinvoices.integrations.ksef.fa3_parser import Fa3ParseError, parse_fa3, to_cost_invoice


@dataclass(frozen=True, slots=True)
class SyncResult:
    ok: bool
    fetched: int
    new: int
    problems: tuple[str, ...] = ()
    trigger: str = "manual"
    new_numbers: tuple[str, ...] = ()


class CostSyncService:
    def __init__(self, session: Session, client: KsefClient, clock: Callable[[], datetime]) -> None:
        self.costs = CostRepository(session)
        self.sync_state = SyncRepository(session)
        self.client = client
        self.clock = clock

    def sync(self, trigger: str = "manual") -> SyncResult:
        started = self.clock()
        state = self.sync_state.state()
        try:
            received = self.client.fetch_purchase_invoices(state.high_water_mark)
        except KsefRateLimitedError as error:
            return self._failed(
                started, state, trigger, f"KSeF limit zapytań: poczekaj {error.retry_after} s"
            )
        except KsefError as error:
            return self._failed(started, state, trigger, f"KSeF niedostępny: {error}")

        new_numbers: list[str] = []
        problems: list[str] = []
        earliest_problem: datetime | None = None
        for invoice in received.invoices:
            try:
                cost = to_cost_invoice(parse_fa3(invoice.xml), invoice.ksef_number)
            except (Fa3ParseError, ValueError) as error:
                problems.append(f"{invoice.ksef_number}: {error}")
                if earliest_problem is None or invoice.storage_time < earliest_problem:
                    earliest_problem = invoice.storage_time
                continue
            if self.costs.add_if_new(cost, invoice.xml, started):
                new_numbers.append(cost.ksef_number)

        high_water_mark = received.high_water_mark or state.high_water_mark
        if earliest_problem is not None:
            # keep the failing invoice inside the next window so it is retried
            high_water_mark = min(
                [m for m in (high_water_mark, earliest_problem - timedelta(microseconds=1)) if m]
            )
        finished = self.clock()
        self.sync_state.save_state(SyncState(high_water_mark, finished, None))
        self.sync_state.add_run(
            SyncRun(
                started,
                finished,
                "ok",
                trigger,
                len(received.invoices),
                len(new_numbers),
                tuple(problems),
            )
        )
        return SyncResult(
            True,
            len(received.invoices),
            len(new_numbers),
            tuple(problems),
            trigger,
            tuple(new_numbers),
        )

    def _failed(
        self, started: datetime, state: SyncState, trigger: str, message: str
    ) -> SyncResult:
        finished = self.clock()
        self.sync_state.save_state(SyncState(state.high_water_mark, state.last_success_at, message))
        self.sync_state.add_run(SyncRun(started, finished, "error", trigger, 0, 0, (message,)))
        return SyncResult(False, 0, 0, (message,), trigger)


@dataclass
class SyncCoordinator:
    """Runs one synchronization at a time, whoever asks (startup task or the Fetch button)."""

    factory: sessionmaker[Session]
    client: KsefClient
    clock: Callable[[], datetime]
    running: bool = False
    last_result: SyncResult | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def run(self, trigger: str = "manual") -> SyncResult | None:
        """Run a synchronization; returns None when another one is already in progress."""
        if not self._lock.acquire(blocking=False):
            return None
        self.running = True
        try:
            with session_scope(self.factory) as session:
                result = CostSyncService(session, self.client, self.clock).sync(trigger)
            self.last_result = result
            return result
        finally:
            self.running = False
            self._lock.release()
