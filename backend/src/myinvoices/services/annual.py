"""Collecting the year's data for the annual settlement and the revenue ledger."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from myinvoices.db.tax_repositories import AnnualContributionRepository
from myinvoices.domain.annual import AnnualSettlement, settle_year
from myinvoices.domain.health_bracket import RULES_BY_YEAR
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.domain.tax import zus_entry_for
from myinvoices.services.reports import ReportService
from myinvoices.services.tax_settings import parse_decimal

PLN = Currency.PLN


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    day: date
    number: str
    ksef_number: str
    contractor: str
    rate: Decimal
    amount: Money


@dataclass(frozen=True, slots=True)
class AnnualView:
    settlement: AnnualSettlement
    entered: bool  # True when the paid contributions were entered for this year
    months_without_revenue: int


class AnnualService:
    def __init__(self, session: Session, clock: Callable[[], datetime]) -> None:
        self.reports = ReportService(session, clock)
        self.months = self.reports.months
        self.contributions = AnnualContributionRepository(session)

    def ledger(self, year: int) -> list[LedgerEntry]:
        """The revenue ledger: one entry per invoice and lump-sum rate."""
        default = self.months.rules().income_tax_rate
        entries: list[LedgerEntry] = []
        for month in range(1, 13):
            for record in self.months.overview(Period(year, month)).invoices:
                invoice = record.invoice
                by_rate: dict[Decimal, Money] = {}
                for line in invoice.lines:
                    rate = line.income_tax_rate if line.income_tax_rate is not None else default
                    by_rate[rate] = by_rate.get(rate, Money.zero(PLN)) + line.net
                entries += [
                    LedgerEntry(
                        invoice.sale_date,
                        str(invoice.number),
                        invoice.ksef_number or "",
                        invoice.contractor.name,
                        rate,
                        amount,
                    )
                    for rate, amount in sorted(by_rate.items())
                ]
        return sorted(entries, key=lambda e: (e.day, e.number, e.rate))

    def _paid_from_history(self, year: int) -> tuple[Money, Money]:
        """Contributions known month by month: recorded payments, else the schedule."""
        rules = self.months.rules()
        social, health = Money.zero(PLN), Money.zero(PLN)
        for month in range(1, 13):
            period = Period(year, month)
            paid = [p for p in rules.contributions_paid if period.contains(p.paid_on)]
            if paid:
                social += Money.sum((p.social for p in paid), PLN)
                health += Money.sum((p.health for p in paid), PLN)
            elif entry := zus_entry_for(rules, period.previous):
                social += entry.social
                health += entry.health
        return social, health

    def _health_declared(self, year: int) -> Money:
        """Health contributions for the year's own months.

        April's declaration also carries the previous year's annual settlement, so April counts
        as no more than May's contribution.
        """
        rules = self.months.rules()
        by_month = {
            month: entry.health
            for month in range(1, 13)
            if (entry := zus_entry_for(rules, Period(year, month)))
        }
        if 4 in by_month and 5 in by_month and by_month[5] < by_month[4]:
            by_month[4] = by_month[5]
        return Money.sum(by_month.values(), PLN)

    def save_paid(self, year: int, social: str, health: str) -> None:
        values = [
            Money(parse_decimal(raw, label).quantize(Decimal("0.01")), PLN)
            for raw, label in ((social, "Składki społeczne"), (health, "Składka zdrowotna"))
        ]
        self.contributions.set(year, values[0], values[1])

    def year(self, year: int) -> AnnualView:
        revenue: dict[Decimal, Money] = {}
        for entry in self.ledger(year):
            revenue[entry.rate] = revenue.get(entry.rate, Money.zero(PLN)) + entry.amount
        figures = self.reports.months_of(year)
        stored = self.contributions.get(year)
        social, health = stored or self._paid_from_history(year)
        settlement = settle_year(
            year,
            revenue,
            social,
            health,
            Money.sum((m.income_tax for m in figures), PLN),
            self._health_declared(year),
            RULES_BY_YEAR.get(year),
        )
        return AnnualView(settlement, stored is not None, sum(not m.invoice_count for m in figures))
