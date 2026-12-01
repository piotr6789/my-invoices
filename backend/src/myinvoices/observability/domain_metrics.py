"""Business metrics read from the database at scrape time.

Reading at scrape time keeps the numbers correct across restarts (counters in memory would reset)
and needs no changes in the services. The queries are tiny aggregates on a local SQLite file.
No amounts, names or identifiers are exposed, only counts, states and timestamps.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

import structlog
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from myinvoices.db.models import (
    BookingRevisionRow,
    CostInvoiceRow,
    InvoiceRow,
    SyncRunRow,
    SyncStateRow,
)

logger = structlog.get_logger("myinvoices.metrics")

SessionFactoryGetter = Callable[[], sessionmaker[Session] | None]


class DomainCollector(Collector):
    def __init__(self, get_session_factory: SessionFactoryGetter) -> None:
        self._get_session_factory = get_session_factory

    def collect(self) -> Iterable[Metric]:
        up = GaugeMetricFamily(
            "myinvoices_domain_metrics_up", "1 when the business metrics could be read"
        )
        factory = self._get_session_factory()
        if factory is None:
            up.add_metric([], 0)
            yield up
            return
        try:
            with factory() as session:
                metrics = list(self._read(session))
        except Exception:
            logger.exception("domain_metrics_failed")
            up.add_metric([], 0)
            yield up
            return
        up.add_metric([], 1)
        yield up
        yield from metrics

    @staticmethod
    def _read(session: Session) -> Iterable[Metric]:
        state = session.get(SyncStateRow, 1)
        last_success = GaugeMetricFamily(
            "myinvoices_ksef_last_success_timestamp_seconds",
            "Unix time of the last successful KSeF synchronization (absent until one succeeded)",
        )
        if state is not None and state.last_success_at is not None:
            last_success.add_metric([], state.last_success_at.timestamp())
            yield last_success

        runs = CounterMetricFamily(
            "myinvoices_ksef_sync_runs", "KSeF synchronization runs by outcome", labels=["status"]
        )
        for status, count in session.execute(
            select(SyncRunRow.status, func.count()).group_by(SyncRunRow.status)
        ):
            runs.add_metric([status], count)
        yield runs

        last_run = session.scalar(select(SyncRunRow).order_by(SyncRunRow.id.desc()).limit(1))
        duration = GaugeMetricFamily(
            "myinvoices_ksef_last_sync_duration_seconds", "Duration of the latest sync run"
        )
        failing = GaugeMetricFamily(
            "myinvoices_ksef_last_sync_failed", "1 when the latest sync run ended in an error"
        )
        if last_run is not None:
            duration.add_metric([], (last_run.finished_at - last_run.started_at).total_seconds())
            failing.add_metric([], 1 if last_run.status == "error" else 0)
            yield duration
            yield failing

        invoices = GaugeMetricFamily(
            "myinvoices_invoices", "Sales invoices by status", labels=["status"]
        )
        for status, count in session.execute(
            select(InvoiceRow.status, func.count()).group_by(InvoiceRow.status)
        ):
            invoices.add_metric([status], count)
        yield invoices

        by_ksef = GaugeMetricFamily(
            "myinvoices_invoices_by_ksef_state",
            "Issued sales invoices by KSeF submission state",
            labels=["state"],
        )
        for ksef_state, count in session.execute(
            select(InvoiceRow.ksef_state, func.count())
            .where(InvoiceRow.status != "draft")
            .group_by(InvoiceRow.ksef_state)
        ):
            by_ksef.add_metric([ksef_state], count)
        yield by_ksef

        costs = GaugeMetricFamily(
            "myinvoices_cost_invoices", "Cost invoices fetched from KSeF", labels=["booked"]
        )
        booked = (
            session.scalar(
                select(func.count()).where(CostInvoiceRow.included_in_revision.is_not(None))
            )
            or 0
        )
        total = session.scalar(select(func.count()).select_from(CostInvoiceRow)) or 0
        costs.add_metric(["yes"], booked)
        costs.add_metric(["no"], total - booked)
        yield costs

        revisions = CounterMetricFamily(
            "myinvoices_booking_revisions", "Booking revisions created so far"
        )
        revisions.add_metric(
            [], session.scalar(select(func.count()).select_from(BookingRevisionRow)) or 0
        )
        yield revisions
