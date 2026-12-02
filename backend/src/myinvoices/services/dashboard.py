"""The dashboard on real data: totals for a period, the monthly revenue bars, recent invoices."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from myinvoices.db.repositories import InvoiceRecord, InvoiceRepository
from myinvoices.domain.invoice import InvoiceStatus
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.services.reports import MonthFigures, ReportService, Totals, totals_of

PERIODS = (("3M", "3M"), ("6M", "6M"), ("12M", "Rok"))
DEFAULT_PERIOD = "12M"  # "Rok": the current calendar year
RECENT_INVOICES = 6
PLN = Currency.PLN


@dataclass(frozen=True, slots=True)
class DashboardView:
    period: str
    months: list[MonthFigures]
    totals: Totals
    taxes: Money
    revenue_delta: Decimal | None
    recent: list[InvoiceRecord]


def window_of(key: str, today: date) -> list[Period]:
    """The months a period key stands for: the current year ("12M") or the last 3 or 6 months."""
    if key == "12M":
        return [Period(today.year, month) for month in range(1, 13)]
    size = int(key.rstrip("M"))
    return [Period.of(today).add_months(-i) for i in range(size - 1, -1, -1)]


def _previous(key: str, window: list[Period]) -> list[Period]:
    """The window right before: last year for "Rok", the preceding N months otherwise."""
    if key == "12M":
        return [Period(p.year - 1, p.month) for p in window]
    return [p.add_months(-len(window)) for p in window]


class DashboardService:
    def __init__(self, session: Session, clock: Callable[[], datetime]) -> None:
        self.session = session
        self.reports = ReportService(session, clock)

    def view(self, key: str, today: date) -> DashboardView:
        window = window_of(key, today)
        months = [self.reports.month(p) for p in window]
        totals = totals_of(months)
        before = totals_of([self.reports.month(p) for p in _previous(key, window)])
        delta = (
            ((totals.revenue - before.revenue).amount / before.revenue.amount * 100).quantize(
                Decimal("0.01")
            )
            if before.revenue.amount
            else None
        )
        issued = InvoiceRepository(self.session).search()
        recent = [r for r in issued if r.invoice.status is InvoiceStatus.ISSUED][:RECENT_INVOICES]
        return DashboardView(
            key,
            months,
            totals,
            totals.income_tax + totals.zus + totals.vat7,
            delta,
            recent,
        )
