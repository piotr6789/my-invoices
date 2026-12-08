"""The month ritual: open -> complete -> booked -> (late invoice) needs re-booking."""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum

from myinvoices.domain.booking import BookingRevision, needs_rebooking
from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.invoice import Invoice
from myinvoices.domain.money import Money
from myinvoices.domain.period import Period


class MonthError(ValueError):
    """A month transition that is not allowed."""


class MonthStatus(StrEnum):
    OPEN = "open"
    COMPLETE = "complete"
    BOOKED = "booked"
    NEEDS_REBOOKING = "needs_rebooking"


def month_status(
    period: Period,
    *,
    completed: bool,
    history: Sequence[BookingRevision],
    invoices: Sequence[Invoice],
    costs: Sequence[CostInvoice],
    carried: Money | None = None,
) -> MonthStatus:
    if history:
        stale = needs_rebooking(period, history, invoices, costs, carried)
        return MonthStatus.NEEDS_REBOOKING if stale else MonthStatus.BOOKED
    return MonthStatus.COMPLETE if completed else MonthStatus.OPEN


def ensure_can_complete(period: Period, invoices: Sequence[Invoice]) -> None:
    """The owner may declare a month complete once it has issued invoices and no drafts."""
    in_month = [i for i in invoices if i.period == period]
    if not any(i.is_issued for i in in_month):
        raise MonthError(f"{period} has no issued invoices")
    if any(not i.is_issued for i in in_month):
        raise MonthError(f"{period} still has draft invoices")


def can_book(status: MonthStatus) -> bool:
    """Booking is unlocked once the month is complete (and again when it needs re-booking)."""
    return status is not MonthStatus.OPEN


def ensure_can_book(status: MonthStatus) -> None:
    if not can_book(status):
        raise MonthError("mark the month complete before booking")
