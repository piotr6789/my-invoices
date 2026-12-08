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
    compared: tuple[tuple[Period, Period], tuple[Period, Period]] | None
    recent: list[InvoiceRecord]


def window_of(key: str, last: Period) -> list[Period]:
    """The months a period key stands for: ``last``'s year ("12M") or the 3 or 6 ending at it."""
    if key == "12M":
        return [Period(last.year, month) for month in range(1, 13)]
    size = int(key.rstrip("M"))
    return [last.add_months(-i) for i in range(size - 1, -1, -1)]


class DashboardService:
    def __init__(self, session: Session, clock: Callable[[], datetime]) -> None:
        self.session = session
        self.reports = ReportService(session, clock)

    def last_invoiced(self, today: date) -> Period:
        """The newest month with revenue. The current month, and the one just ended, are often
        not invoiced yet; counting them as zero would distort every figure and comparison."""
        current = Period.of(today)
        for back in range(3):
            period = current.add_months(-back)
            if self.reports.month(period).revenue.amount:
                return period
        return current  # a longer gap is real and should show

    def view(self, key: str, today: date) -> DashboardView:
        last = self.last_invoiced(today)
        window = window_of(key, Period.of(today) if key == "12M" else last)
        months = [self.reports.month(p) for p in window]
        totals = totals_of(months)
        # Compare only invoiced months: with the same months a year ago, or the ones just before.
        compared = [p for p in window if p <= last] if key == "12M" else window
        step = 12 if key == "12M" else len(window)
        earlier = [p.add_months(-step) for p in compared]
        now_revenue = totals_of([m for m in months if m.period in compared]).revenue
        before = totals_of([self.reports.month(p) for p in earlier]).revenue
        delta = (
            ((now_revenue - before).amount / before.amount * 100).quantize(Decimal("0.01"))
            if compared and before.amount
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
            ((compared[0], compared[-1]), (earlier[0], earlier[-1])) if delta is not None else None,
            recent,
        )
