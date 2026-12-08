"""The monthly ritual on real data: complete the month, book it, re-book after late invoices, pay.

Inputs of a booking are the issued invoices of the month and the cost invoices *received* in it
(KSeF number date). Each cost invoice deducts its own VAT percentage: the invoice override, else
the rule of its seller, else the default. Booking is idempotent and creates a new immutable
revision only when the inputs changed (domain/booking.py, ADR-0005).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from myinvoices.db.repositories import CostRecord, CostRepository, InvoiceRecord, InvoiceRepository
from myinvoices.db.tax_repositories import (
    BookingRepository,
    ContributionPaymentRepository,
    DeductionRuleRepository,
    MonthRepository,
    PayeeAccountRepository,
    PaymentRepository,
    ReferenceRepository,
    TaxSettingsRepository,
    ZusRepository,
)
from myinvoices.domain.booking import (
    BookingError,
    BookingResult,
    BookingRevision,
    ObligationChange,
    book,
    diff_obligations,
    needs_rebooking,
)
from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.invoice import Invoice
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.month import (
    MonthError,
    MonthStatus,
    ensure_can_book,
    ensure_can_complete,
    month_status,
)
from myinvoices.domain.period import Period
from myinvoices.domain.tax import LumpSumTaxEngine, Obligation, ObligationKind, TaxRules
from myinvoices.services.cost_deduction import without_excluded_lines
from myinvoices.services.errors import ServiceError


@dataclass(frozen=True, slots=True)
class CostLine:
    record: CostRecord
    effective_percent: Decimal
    source: str  # invoice | seller | default
    cost: CostInvoice  # with the effective percentage applied

    @property
    def late(self) -> bool:
        return self.record.included_in_revision is None


@dataclass(frozen=True, slots=True)
class ObligationView:
    obligation: Obligation
    payee_account: str | None
    paid_at: datetime | None


@dataclass(frozen=True, slots=True)
class Deadline:
    period: Period
    view: ObligationView
    days_left: int


@dataclass(frozen=True, slots=True)
class MonthOverview:
    period: Period
    status: MonthStatus
    invoices: list[InvoiceRecord]
    drafts: list[InvoiceRecord]
    costs: list[CostLine]
    revision: BookingRevision | None
    previous: BookingRevision | None
    changes: tuple[ObligationChange, ...]
    obligations: list[ObligationView]
    preview: list[ObligationView]  # what booking would compute now (empty when nothing to book)
    history: list[BookingRevision]
    reference: dict[ObligationKind, Decimal] = field(default_factory=dict)

    @property
    def total_due(self) -> Money:
        """All booked obligations together; a VAT surplus is not netted against the others."""
        return _total(self.obligations)

    @property
    def left_to_pay(self) -> Money:
        return _total([v for v in self.obligations if v.paid_at is None])

    def comparison(self) -> list[tuple[ObligationKind, Decimal, Decimal, Decimal]]:
        """(kind, ours, inFakt, difference) for every obligation with a reference amount."""
        shown = self.obligations or self.preview
        return [
            (
                v.obligation.kind,
                v.obligation.amount.amount,
                self.reference[v.obligation.kind],
                v.obligation.amount.amount - self.reference[v.obligation.kind],
            )
            for v in shown
            if v.obligation.kind in self.reference
        ]


def _total(views: list[ObligationView]) -> Money:
    total = Money.zero(Currency.PLN)
    for view in views:
        if view.obligation.amount.amount > 0:
            total += view.obligation.amount
    return total


class MonthService:
    def __init__(self, session: Session, clock: Callable[[], datetime]) -> None:
        self.invoices = InvoiceRepository(session)
        self.costs = CostRepository(session)
        self.months = MonthRepository(session)
        self.bookings = BookingRepository(session)
        self.payments = PaymentRepository(session)
        self.references = ReferenceRepository(session)
        self.accounts = PayeeAccountRepository(session)
        self.deductions = DeductionRuleRepository(session)
        self.settings = TaxSettingsRepository(session)
        self.zus = ZusRepository(session)
        self.payments_made = ContributionPaymentRepository(session)
        self.clock = clock

    # -- configuration -------------------------------------------------------------------------
    def rules(self) -> TaxRules:
        rate, _ = self.settings.get()
        entries = tuple(self.zus.all())
        return TaxRules(
            income_tax_rate=rate,
            zus_monthly=Money.zero(Currency.PLN),
            zus_schedule=entries,
            contributions_paid=tuple(p for _, p in self.payments_made.all()),
            verified=False,
        )

    def vat_carried(self, period: Period) -> Money:
        """Input VAT surplus the previous month's latest booking passes on to ``period``."""
        history = self.bookings.history(period.previous)
        if history:
            balance = history[-1].obligation(ObligationKind.VAT7).amount
            if balance.amount < 0:
                return balance * -1
        return Money.zero(Currency.PLN)

    def engine(self, period: Period) -> LumpSumTaxEngine:
        rules = replace(self.rules(), vat_carried_forward=self.vat_carried(period))
        return LumpSumTaxEngine(rules, self.accounts.all())

    # -- inputs --------------------------------------------------------------------------------
    def _cost_lines(self, period: Period) -> list[CostLine]:
        _, default = self.settings.get()
        by_seller = self.deductions.all()
        excluded = self.deductions.excluded_lines()
        lines: list[CostLine] = []
        for record in sorted(
            self.costs.for_period(period), key=lambda r: r.cost.acquired_on or period.first_day
        ):
            if record.deduction_override is not None:
                percent, source = record.deduction_override, "invoice"
            elif record.cost.seller_nip in by_seller:
                percent, source = by_seller[record.cost.seller_nip], "seller"
            else:
                percent, source = default, "default"
            if source != "invoice":
                fragment = excluded.get(record.cost.seller_nip, "")
                percent = without_excluded_lines(record, percent, fragment)
            lines.append(
                CostLine(record, percent, source, replace(record.cost, deduction_percent=percent))
            )
        return lines

    def _in_period(self, period: Period) -> tuple[list[InvoiceRecord], list[InvoiceRecord]]:
        everything = self.invoices.accounted_in(period)
        issued = [r for r in everything if r.invoice.is_issued]
        drafts = [r for r in everything if not r.invoice.is_issued]
        return issued, drafts

    @staticmethod
    def _domain(records: list[InvoiceRecord]) -> list[Invoice]:
        return [r.invoice for r in records]

    def _status(
        self,
        period: Period,
        issued: list[InvoiceRecord],
        costs: list[CostLine],
        history: list[BookingRevision],
    ) -> MonthStatus:
        return month_status(
            period,
            completed=self.months.completed_at(period) is not None,
            history=history,
            invoices=self._domain(issued),
            costs=[c.cost for c in costs],
            carried=self.vat_carried(period),
        )

    # -- reading -------------------------------------------------------------------------------
    def overview(self, period: Period) -> MonthOverview:
        issued, drafts = self._in_period(period)
        costs = self._cost_lines(period)
        history = self.bookings.history(period)
        status = self._status(period, issued, costs, history)
        revision = history[-1] if history else None
        previous = history[-2] if len(history) > 1 else None
        paid = self.payments.paid(period)
        accounts = self.accounts.all()

        def view(items: tuple[Obligation, ...] | list[Obligation]) -> list[ObligationView]:
            return [ObligationView(o, accounts.get(o.kind), paid.get(o.kind)) for o in items]

        preview: list[ObligationView] = []
        changes: tuple[ObligationChange, ...] = ()
        if issued:
            computed = self.engine(period).compute(
                period, self._domain(issued), [c.cost for c in costs]
            )
            preview = view(computed)
            if revision is not None and status is MonthStatus.NEEDS_REBOOKING:
                fresh = BookingRevision(
                    period, revision.number + 1, self.clock(), (), (), computed, "preview"
                )
                changes = diff_obligations(revision, fresh)
        obligations = view(list(revision.obligations)) if revision else []
        return MonthOverview(
            period,
            status,
            issued,
            drafts,
            costs,
            revision,
            previous,
            changes,
            obligations,
            preview,
            history,
            self.references.get(period),
        )

    def periods(self) -> list[Period]:
        """Months that have invoices or received cost invoices, newest first."""
        found = {r.invoice.period for r in self.invoices.search()}
        found |= {r.cost.period for r in self.costs.all()}
        found |= self.bookings.booked_periods()
        return sorted(found, reverse=True)

    def deadlines(self, today: date) -> list[Deadline]:
        """Unpaid obligations of every booked month (latest revision), soonest due date first."""
        accounts = self.accounts.all()
        found: list[Deadline] = []
        for period in self.bookings.booked_periods():
            revision = self.bookings.history(period)[-1]
            paid = self.payments.paid(period)
            for obligation in revision.obligations:
                if obligation.kind in paid:
                    continue
                view = ObligationView(obligation, accounts.get(obligation.kind), None)
                found.append(Deadline(period, view, (obligation.due_date - today).days))
        return sorted(found, key=lambda d: (d.view.obligation.due_date, d.view.obligation.kind))

    # -- actions -------------------------------------------------------------------------------
    def complete(self, period: Period) -> None:
        issued, drafts = self._in_period(period)
        try:
            ensure_can_complete(period, self._domain([*issued, *drafts]))
        except MonthError as error:
            raise ServiceError(_translate(str(error))) from error
        self.months.set_completed(period, self.clock())

    def reopen(self, period: Period) -> None:
        if self.bookings.history(period):
            raise ServiceError("Zaksięgowanego miesiąca nie można otworzyć ponownie")
        self.months.set_completed(period, None)

    def book(self, period: Period) -> BookingResult:
        issued, _ = self._in_period(period)
        costs = self._cost_lines(period)
        history = self.bookings.history(period)
        try:
            ensure_can_book(self._status(period, issued, costs, history))
            result = book(
                period,
                self._domain(issued),
                [c.cost for c in costs],
                self.engine(period),
                history,
                self.clock(),
                self.vat_carried(period),
            )
        except (MonthError, BookingError) as error:
            raise ServiceError(_translate(str(error))) from error
        if result.created:
            self.bookings.add(result.revision)
            self.costs.mark_included(list(result.revision.cost_ids), result.revision.number)
        return result

    def mark_paid(self, period: Period, kind: ObligationKind, paid: bool) -> None:
        if not self.bookings.history(period):
            raise ServiceError("Najpierw zaksięguj miesiąc")
        self.payments.set_paid(period, kind, self.clock() if paid else None)

    def set_reference(self, period: Period, kind: ObligationKind, amount: Decimal | None) -> None:
        """Remember what inFakt shows for an obligation (None clears it)."""
        if amount is not None and abs(amount) > Decimal(10) ** 9:
            raise ServiceError("Kwota jest poza zakresem")
        self.references.set(period, kind, amount)

    def set_cost_deduction(self, ksef_number: str, percent: Decimal | None) -> None:
        if percent is not None and not Decimal(0) <= percent <= Decimal(100):
            raise ServiceError("Procent odliczenia musi być między 0 a 100")
        if not self.costs.set_deduction(ksef_number, percent):
            raise ServiceError("Nie znaleziono faktury kosztowej")

    def stale(self, period: Period) -> bool:
        issued, _ = self._in_period(period)
        costs = self._cost_lines(period)
        return needs_rebooking(
            period,
            self.bookings.history(period),
            self._domain(issued),
            [c.cost for c in costs],
            self.vat_carried(period),
        )


_TRANSLATIONS = {
    "mark the month complete before booking": "Najpierw oznacz miesiąc jako kompletny",
}


def _translate(message: str) -> str:
    if message in _TRANSLATIONS:
        return _TRANSLATIONS[message]
    if message.endswith("has no issued invoices"):
        return "W tym miesiącu nie ma jeszcze wystawionych faktur"
    if message.endswith("still has draft invoices"):
        return "W tym miesiącu są jeszcze szkice faktur: wystaw je lub usuń"
    if message.startswith("nothing to book"):
        return "Nie ma czego księgować: brak wystawionych faktur"
    return message
