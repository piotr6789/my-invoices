"""Repositories for tax settings, month state, booking revisions and payments (Phase 5)."""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from myinvoices.db.models import (
    AnnualContributionRow,
    BookingRevisionRow,
    ContributionPaymentRow,
    DeductionRuleRow,
    JpkProfileRow,
    MonthStateRow,
    ObligationPaymentRow,
    PayeeAccountRow,
    ReferenceFigureRow,
    TaxSettingsRow,
    ZusEntryRow,
)
from myinvoices.domain.booking import BookingRevision
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.domain.tax import (
    ContributionPayment,
    Obligation,
    ObligationKind,
    ObligationPart,
    ZusEntry,
)


def _pln(value: Decimal | str) -> Money:
    return Money(Decimal(value), Currency.PLN)


class TaxSettingsRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self) -> tuple[Decimal, Decimal]:
        """(income tax rate %, default VAT deduction %); 12 and 100 until the owner changes them."""
        row = self.session.get(TaxSettingsRow, 1)
        if row is None:
            return Decimal(12), Decimal(100)
        return row.income_tax_rate, row.default_vat_deduction_percent

    def save(self, income_tax_rate: Decimal, default_deduction: Decimal) -> None:
        row = self.session.get(TaxSettingsRow, 1) or TaxSettingsRow(id=1)
        row.income_tax_rate = income_tax_rate
        row.default_vat_deduction_percent = default_deduction
        self.session.add(row)
        self.session.flush()


class ContributionPaymentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def all(self) -> list[tuple[int, ContributionPayment]]:
        rows = self.session.scalars(
            select(ContributionPaymentRow).order_by(
                ContributionPaymentRow.paid_on, ContributionPaymentRow.id
            )
        )
        return [
            (
                r.id,
                ContributionPayment(r.paid_on, _pln(r.social), _pln(r.health), _pln(r.labor_fund)),
            )
            for r in rows
        ]

    def add(self, payment: ContributionPayment) -> None:
        self.session.add(
            ContributionPaymentRow(
                paid_on=payment.paid_on,
                social=payment.social.amount,
                health=payment.health.amount,
                labor_fund=payment.labor_fund.amount,
            )
        )
        self.session.flush()

    def delete(self, payment_id: int) -> None:
        self.session.execute(
            delete(ContributionPaymentRow).where(ContributionPaymentRow.id == payment_id)
        )


class ZusRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def all(self) -> list[ZusEntry]:
        rows = self.session.scalars(
            select(ZusEntryRow).order_by(ZusEntryRow.effective_year, ZusEntryRow.effective_month)
        )
        return [
            ZusEntry(
                Period(r.effective_year, r.effective_month),
                _pln(r.social),
                _pln(r.health),
                _pln(r.labor_fund),
            )
            for r in rows
        ]

    def save(self, entry: ZusEntry) -> None:
        """Add an entry, or replace the one that starts in the same month."""
        row = self.session.scalar(
            select(ZusEntryRow).where(
                ZusEntryRow.effective_year == entry.effective_from.year,
                ZusEntryRow.effective_month == entry.effective_from.month,
            )
        ) or ZusEntryRow(
            effective_year=entry.effective_from.year, effective_month=entry.effective_from.month
        )
        row.social = entry.social.amount
        row.health = entry.health.amount
        row.labor_fund = entry.labor_fund.amount
        self.session.add(row)
        self.session.flush()

    def delete(self, period: Period) -> None:
        self.session.execute(
            delete(ZusEntryRow).where(
                ZusEntryRow.effective_year == period.year,
                ZusEntryRow.effective_month == period.month,
            )
        )


class PayeeAccountRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def all(self) -> dict[ObligationKind, str]:
        return {
            ObligationKind(r.kind): r.account for r in self.session.scalars(select(PayeeAccountRow))
        }

    def set(self, kind: ObligationKind, account: str) -> None:
        row = self.session.get(PayeeAccountRow, kind.value)
        if not account.strip():
            if row is not None:
                self.session.delete(row)
            return
        row = row or PayeeAccountRow(kind=kind.value)
        row.account = account.strip()
        self.session.add(row)
        self.session.flush()


class JpkProfileRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self) -> dict[str, str]:
        row = self.session.get(JpkProfileRow, 1)
        return {} if row is None else {str(k): str(v) for k, v in json.loads(row.data).items()}

    def save(self, values: dict[str, str]) -> None:
        row = self.session.get(JpkProfileRow, 1) or JpkProfileRow(id=1)
        row.data = json.dumps(values, ensure_ascii=False)
        self.session.add(row)
        self.session.flush()


class AnnualContributionRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, year: int) -> tuple[Money, Money] | None:
        row = self.session.get(AnnualContributionRow, year)
        if row is None:
            return None
        return Money(row.social, Currency.PLN), Money(row.health, Currency.PLN)

    def set(self, year: int, social: Money, health: Money) -> None:
        row = self.session.get(AnnualContributionRow, year) or AnnualContributionRow(year=year)
        row.social = social.amount
        row.health = health.amount
        self.session.add(row)
        self.session.flush()


class DeductionRuleRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def all(self) -> dict[str, Decimal]:
        return {r.seller_nip: r.percent for r in self.session.scalars(select(DeductionRuleRow))}

    def notes(self) -> dict[str, str]:
        return {r.seller_nip: r.note for r in self.session.scalars(select(DeductionRuleRow))}

    def excluded_lines(self) -> dict[str, str]:
        """Per seller: invoice lines whose name contains this text are never deducted."""
        rows = self.session.scalars(select(DeductionRuleRow))
        return {r.seller_nip: r.excluded_line for r in rows if r.excluded_line}

    def set(
        self, seller_nip: str, percent: Decimal, note: str = "", excluded_line: str = ""
    ) -> None:
        row = self.session.get(DeductionRuleRow, seller_nip) or DeductionRuleRow(
            seller_nip=seller_nip
        )
        row.percent = percent
        row.note = note.strip()
        row.excluded_line = excluded_line.strip()
        self.session.add(row)
        self.session.flush()

    def delete(self, seller_nip: str) -> None:
        row = self.session.get(DeductionRuleRow, seller_nip)
        if row is not None:
            self.session.delete(row)


class MonthRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def completed_at(self, period: Period) -> datetime | None:
        row = self.session.get(MonthStateRow, (period.year, period.month))
        return None if row is None else row.completed_at

    def set_completed(self, period: Period, when: datetime | None) -> None:
        row = self.session.get(MonthStateRow, (period.year, period.month)) or MonthStateRow(
            year=period.year, month=period.month
        )
        row.completed_at = when
        self.session.add(row)
        self.session.flush()


def _revision_from_row(row: BookingRevisionRow) -> BookingRevision:
    obligations = tuple(
        Obligation(
            ObligationKind(o["kind"]),
            _pln(o["amount"]),
            date.fromisoformat(o["due_date"]),
            None,
            tuple(ObligationPart(p["label"], _pln(p["amount"])) for p in o.get("parts", [])),
        )
        for o in json.loads(row.obligations)
    )
    return BookingRevision(
        Period(row.year, row.month),
        row.number,
        row.booked_at,
        tuple(json.loads(row.invoice_numbers)),
        tuple(json.loads(row.cost_ids)),
        obligations,
        row.fingerprint,
    )


class BookingRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def history(self, period: Period) -> list[BookingRevision]:
        rows = self.session.scalars(
            select(BookingRevisionRow)
            .where(BookingRevisionRow.year == period.year, BookingRevisionRow.month == period.month)
            .order_by(BookingRevisionRow.number)
        )
        return [_revision_from_row(r) for r in rows]

    def booked_periods(self) -> set[Period]:
        rows = self.session.execute(
            select(BookingRevisionRow.year, BookingRevisionRow.month).distinct()
        )
        return {Period(y, m) for y, m in rows}

    def add(self, revision: BookingRevision) -> None:
        self.session.add(
            BookingRevisionRow(
                year=revision.period.year,
                month=revision.period.month,
                number=revision.number,
                booked_at=revision.booked_at,
                invoice_numbers=json.dumps(list(revision.invoice_numbers)),
                cost_ids=json.dumps(list(revision.cost_ids)),
                obligations=json.dumps(
                    [
                        {
                            "kind": o.kind.value,
                            "amount": str(o.amount.amount),
                            "due_date": o.due_date.isoformat(),
                            "parts": [
                                {"label": p.label, "amount": str(p.amount.amount)} for p in o.parts
                            ],
                        }
                        for o in revision.obligations
                    ]
                ),
                fingerprint=revision.fingerprint,
            )
        )
        self.session.flush()


class PaymentRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def paid(self, period: Period) -> dict[ObligationKind, datetime]:
        rows = self.session.scalars(
            select(ObligationPaymentRow).where(
                ObligationPaymentRow.year == period.year, ObligationPaymentRow.month == period.month
            )
        )
        return {ObligationKind(r.kind): r.paid_at for r in rows}

    def set_paid(self, period: Period, kind: ObligationKind, when: datetime | None) -> None:
        row = self.session.scalar(
            select(ObligationPaymentRow).where(
                ObligationPaymentRow.year == period.year,
                ObligationPaymentRow.month == period.month,
                ObligationPaymentRow.kind == kind.value,
            )
        )
        if when is None:
            if row is not None:
                self.session.delete(row)
            return
        row = row or ObligationPaymentRow(year=period.year, month=period.month, kind=kind.value)
        row.paid_at = when
        self.session.add(row)
        self.session.flush()


class ReferenceRepository:
    """Amounts entered from inFakt, to compare with what this app computes."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, period: Period) -> dict[ObligationKind, Decimal]:
        rows = self.session.scalars(
            select(ReferenceFigureRow).where(
                ReferenceFigureRow.year == period.year, ReferenceFigureRow.month == period.month
            )
        )
        return {ObligationKind(r.kind): Decimal(r.amount) for r in rows}

    def set(self, period: Period, kind: ObligationKind, amount: Decimal | None) -> None:
        row = self.session.scalar(
            select(ReferenceFigureRow).where(
                ReferenceFigureRow.year == period.year,
                ReferenceFigureRow.month == period.month,
                ReferenceFigureRow.kind == kind.value,
            )
        )
        if amount is None:
            if row is not None:
                self.session.delete(row)
            return
        row = row or ReferenceFigureRow(year=period.year, month=period.month, kind=kind.value)
        row.amount = format(amount, "f")
        self.session.add(row)
        self.session.flush()
