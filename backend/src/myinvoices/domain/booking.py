"""Booking (księgowanie) of a month with immutable, comparable revisions.

Booking a month computes its obligations from the issued invoices and cost invoices of that
period and records the exact inputs as a *revision*. Booking again with unchanged inputs creates
nothing (idempotent); with changed inputs (for example a cost invoice fetched later) it creates
revision N+1 and exposes the difference. Earlier revisions are never modified.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from myinvoices.domain.cost_invoice import CostInvoice, deduplicate
from myinvoices.domain.invoice import Invoice
from myinvoices.domain.money import Money
from myinvoices.domain.period import Period
from myinvoices.domain.tax import OBLIGATION_ORDER, Obligation, ObligationKind, TaxEngine


class BookingError(ValueError):
    """The booking history or inputs are inconsistent."""


@dataclass(frozen=True, slots=True)
class BookingRevision:
    period: Period
    number: int
    booked_at: datetime
    invoice_numbers: tuple[str, ...]
    cost_ids: tuple[str, ...]
    obligations: tuple[Obligation, ...]
    fingerprint: str

    def __post_init__(self) -> None:
        if self.number < 1:
            raise BookingError("revision numbers start at 1")
        if self.booked_at.tzinfo is None:
            raise BookingError("booked_at must be timezone-aware")

    def obligation(self, kind: ObligationKind) -> Obligation:
        return next(o for o in self.obligations if o.kind is kind)


@dataclass(frozen=True, slots=True)
class ObligationChange:
    kind: ObligationKind
    before: Money
    after: Money

    @property
    def delta(self) -> Money:
        return self.after - self.before

    @property
    def changed(self) -> bool:
        return self.before != self.after


@dataclass(frozen=True, slots=True)
class BookingResult:
    revision: BookingRevision
    created: bool
    changes: tuple[ObligationChange, ...]
    new_cost_ids: tuple[str, ...]


def _amount(value: Money) -> str:
    return format(value.amount.normalize(), "f") if value.amount != 0 else "0"


def select_inputs(
    period: Period, invoices: Sequence[Invoice], costs: Sequence[CostInvoice]
) -> tuple[list[Invoice], list[CostInvoice]]:
    """Only issued invoices and (deduplicated) cost invoices that belong to ``period``."""
    issued = sorted(
        (i for i in invoices if i.is_issued and i.period == period),
        key=lambda i: i.number.sort_key if i.number else (0, 0, 0),
    )
    unique_costs = sorted(
        (c for c in deduplicate(list(costs)) if c.period == period), key=lambda c: c.ksef_number
    )
    return issued, unique_costs


def fingerprint(
    invoices: Sequence[Invoice], costs: Sequence[CostInvoice], carried: Money | None = None
) -> str:
    """A stable hash of everything that influences the result: identities and amounts."""
    parts = [f"S|{i.number}|{_amount(i.totals.net)}|{_amount(i.totals.vat)}" for i in invoices]
    parts += [
        f"C|{c.ksef_number}|{_amount(c.net)}|{_amount(c.vat)}|{c.deduction_percent.normalize():f}"
        for c in costs
    ]
    if carried is not None and not carried.is_zero():  # absent keeps older fingerprints valid
        parts.append(f"V|{_amount(carried)}")
    return hashlib.sha256("\n".join(sorted(parts)).encode()).hexdigest()


def _check_history(period: Period, history: Sequence[BookingRevision]) -> None:
    for expected, revision in enumerate(history, start=1):
        if revision.period != period:
            raise BookingError(f"revision {revision.number} belongs to {revision.period}")
        if revision.number != expected:
            raise BookingError("booking history must be numbered 1..n without gaps")


def needs_rebooking(
    period: Period,
    history: Sequence[BookingRevision],
    invoices: Sequence[Invoice],
    costs: Sequence[CostInvoice],
    carried: Money | None = None,
) -> bool:
    """True when the month was booked and its inputs have changed since the latest revision."""
    _check_history(period, history)
    if not history:
        return False
    issued, unique_costs = select_inputs(period, invoices, costs)
    return history[-1].fingerprint != fingerprint(issued, unique_costs, carried)


def diff_obligations(old: BookingRevision, new: BookingRevision) -> tuple[ObligationChange, ...]:
    return tuple(
        ObligationChange(kind, old.obligation(kind).amount, new.obligation(kind).amount)
        for kind in OBLIGATION_ORDER
    )


def book(
    period: Period,
    invoices: Sequence[Invoice],
    costs: Sequence[CostInvoice],
    engine: TaxEngine,
    history: Sequence[BookingRevision],
    booked_at: datetime,
    carried: Money | None = None,
) -> BookingResult:
    """Book ``period``; returns the latest revision and whether a new one was created."""
    _check_history(period, history)
    issued, unique_costs = select_inputs(period, invoices, costs)
    if not issued:
        raise BookingError(f"nothing to book: no issued invoices in {period}")
    current = fingerprint(issued, unique_costs, carried)
    latest = history[-1] if history else None
    if latest is not None and latest.fingerprint == current:
        return BookingResult(latest, False, (), ())

    revision = BookingRevision(
        period=period,
        number=len(history) + 1,
        booked_at=booked_at,
        invoice_numbers=tuple(str(i.number) for i in issued),
        cost_ids=tuple(c.ksef_number for c in unique_costs),
        obligations=engine.compute(period, issued, unique_costs),
        fingerprint=current,
    )
    if latest is None:
        return BookingResult(revision, True, (), revision.cost_ids)
    new_costs = tuple(c for c in revision.cost_ids if c not in latest.cost_ids)
    return BookingResult(revision, True, diff_obligations(latest, revision), new_costs)


def total_payable(revision: BookingRevision) -> Decimal:
    return sum((o.payable.amount for o in revision.obligations), Decimal(0))
