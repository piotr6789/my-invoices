"""Monthly and yearly summaries built from the same data and rules as the booking.

A month that is booked uses its latest booking revision; any other month uses the engine's
preview (``estimated``). "In hand" is cash-based: net revenue minus net costs, the VAT on costs
that cannot be deducted, the lump-sum tax and ZUS. VAT-7 only passes output VAT through, so it is
shown but does not reduce the result.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from myinvoices.domain.health_bracket import RULES_BY_YEAR, ThresholdStatus, assess
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.month import MonthStatus
from myinvoices.domain.period import Period
from myinvoices.domain.tax import ObligationKind
from myinvoices.services.month import MonthService

PLN = Currency.PLN
ZERO = Money.zero(PLN)


@dataclass(frozen=True, slots=True)
class MonthFigures:
    period: Period
    revenue: Money
    output_vat: Money
    costs_net: Money
    costs_vat: Money
    deductible_vat: Money
    income_tax: Money
    zus: Money
    vat7: Money
    status: MonthStatus
    invoice_count: int
    cost_count: int

    @property
    def estimated(self) -> bool:
        return self.status in (MonthStatus.OPEN, MonthStatus.COMPLETE)

    @property
    def costs_total(self) -> Money:
        """Costs that really reduce the result: net plus the VAT that cannot be deducted."""
        return self.costs_net + self.costs_vat - self.deductible_vat

    @property
    def profit(self) -> Money:
        return self.revenue - self.costs_total - self.income_tax - self.zus

    @property
    def has_data(self) -> bool:
        return bool(self.invoice_count or self.cost_count)


@dataclass(frozen=True, slots=True)
class ContractorFigures:
    name: str
    invoices: int
    net: Money
    hours: Decimal
    hourly_net: Money
    hourly_rate: Money | None  # None when nothing was billed per hour


@dataclass(frozen=True, slots=True)
class Totals:
    revenue: Money
    costs_net: Money
    costs_total: Money
    income_tax: Money
    zus: Money
    vat7: Money
    profit: Money


@dataclass(frozen=True, slots=True)
class YearReport:
    year: int
    months: list[MonthFigures]
    totals: Totals
    previous: Totals | None
    contractors: list[ContractorFigures]


def _sum(items: list[Money]) -> Money:
    return Money.sum(items, PLN)


def totals_of(months: list[MonthFigures]) -> Totals:
    return Totals(
        revenue=_sum([m.revenue for m in months]),
        costs_net=_sum([m.costs_net for m in months]),
        costs_total=_sum([m.costs_total for m in months]),
        income_tax=_sum([m.income_tax for m in months]),
        zus=_sum([m.zus for m in months]),
        vat7=_sum([m.vat7 for m in months]),
        profit=_sum([m.profit for m in months]),
    )


class ReportService:
    def __init__(self, session: Session, clock: Callable[[], datetime]) -> None:
        self.months = MonthService(session, clock)

    def month(self, period: Period) -> MonthFigures:
        overview = self.months.overview(period)
        shown = overview.obligations or overview.preview
        amounts = {v.obligation.kind: v.obligation.amount for v in shown}
        invoices = [r.invoice for r in overview.invoices]
        costs = [c.cost for c in overview.costs]
        return MonthFigures(
            period=period,
            revenue=_sum([i.totals.net for i in invoices]),
            output_vat=_sum([i.totals.vat for i in invoices]),
            costs_net=_sum([c.net for c in costs]),
            costs_vat=_sum([c.vat for c in costs]),
            deductible_vat=_sum([c.deductible_vat for c in costs]),
            income_tax=amounts.get(ObligationKind.INCOME_TAX, ZERO),
            zus=amounts.get(ObligationKind.ZUS, ZERO),
            vat7=amounts.get(ObligationKind.VAT7, ZERO),
            status=overview.status,
            invoice_count=len(invoices),
            cost_count=len(costs),
        )

    def months_of(self, year: int) -> list[MonthFigures]:
        return [self.month(Period(year, m)) for m in range(1, 13)]

    def contractors(self, periods: list[Period]) -> list[ContractorFigures]:
        grouped: dict[str, list[tuple[Money, Decimal, Money]]] = defaultdict(list)
        for period in periods:
            for record in self.months.overview(period).invoices:
                invoice = record.invoice
                hours, hourly_net = Decimal(0), ZERO
                before = invoice.correction.before if invoice.correction else ()
                for sign, lines in ((1, invoice.lines), (-1, before)):
                    for line in lines:
                        if line.unit.lower().startswith("godz"):
                            hours += sign * line.quantity
                            hourly_net += line.net if sign > 0 else -line.net
                grouped[invoice.contractor.name].append((invoice.totals.net, hours, hourly_net))
        result = []
        for name, rows in grouped.items():
            hours = sum((h for _, h, _ in rows), Decimal(0))
            hourly_net = _sum([n for _, _, n in rows])
            result.append(
                ContractorFigures(
                    name=name,
                    invoices=len(rows),
                    net=_sum([n for n, _, _ in rows]),
                    hours=hours,
                    hourly_net=hourly_net,
                    hourly_rate=(hourly_net / hours).rounded(2) if hours else None,
                )
            )
        return sorted(result, key=lambda c: c.net.amount, reverse=True)

    def year(self, year: int) -> YearReport:
        months = self.months_of(year)
        previous_months = self.months_of(year - 1)
        previous = totals_of(previous_months) if any(m.has_data for m in previous_months) else None
        return YearReport(
            year=year,
            months=months,
            totals=totals_of(months),
            previous=previous,
            contractors=self.contractors([m.period for m in months if m.has_data]),
        )

    def threshold(self, report: YearReport, today: date) -> ThresholdStatus | None:
        """Revenue against the health contribution brackets (None for years without rules)."""
        rules = RULES_BY_YEAR.get(report.year)
        if rules is None or report.year > today.year:
            return None
        through = Period.of(today) if report.year == today.year else Period(report.year, 12)
        return assess(rules, {m.period.month: m.revenue for m in report.months}, through)

    def years_with_data(self) -> list[int]:
        return sorted({p.year for p in self.months.periods()}, reverse=True)
