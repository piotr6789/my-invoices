"""Collecting the data of the JPK files and checking the result against the official schema."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from myinvoices.db.repositories import InvoiceRecord, SellerRepository
from myinvoices.db.tax_repositories import JpkProfileRepository
from myinvoices.domain.period import Period
from myinvoices.integrations.jpk import xsd
from myinvoices.integrations.jpk.builder import (
    JpkError,
    VatSummary,
    build_ewp,
    build_fa,
    build_v7m,
    summarize,
)
from myinvoices.integrations.jpk.model import (
    FullInvoice,
    InvoiceRow,
    LedgerRow,
    PurchaseDocument,
    RateAmount,
    SalesDocument,
    Taxpayer,
)
from myinvoices.services.errors import ServiceError
from myinvoices.services.month import MonthOverview, MonthService

FIRST_V7M3 = Period(2026, 2)

# key, label, required
PROFILE_FIELDS = (
    ("tax_office", "Kod urzędu skarbowego (4 cyfry)", True),
    ("first_name", "Imię", True),
    ("last_name", "Nazwisko", True),
    ("birth_date", "Data urodzenia (RRRR-MM-DD)", True),
    ("email", "E-mail", True),
    ("voivodeship", "Województwo", True),
    ("county", "Powiat", True),
    ("commune", "Gmina", True),
    ("street", "Ulica", False),
    ("house", "Nr domu", True),
    ("flat", "Nr lokalu", False),
    ("city", "Miejscowość", True),
    ("postal_code", "Kod pocztowy", True),
)


@dataclass(frozen=True, slots=True)
class JpkFile:
    name: str
    content: bytes


class JpkService:
    def __init__(self, session: Session, clock: Callable[[], datetime]) -> None:
        self.months = MonthService(session, clock)
        self.profiles = JpkProfileRepository(session)
        self.sellers = SellerRepository(session)
        self.clock = clock

    # -- the owner's data ----------------------------------------------------------------------
    def profile(self) -> dict[str, str]:
        return self.profiles.get()

    def save_profile(self, values: Mapping[str, str]) -> None:
        clean = {key: values.get(key, "").strip() for key, _, _ in PROFILE_FIELDS}
        problems = [
            f"Uzupełnij: {label}"
            for key, label, required in PROFILE_FIELDS
            if required and not clean[key]
        ]
        if clean["tax_office"] and not re.fullmatch(r"\d{4}", clean["tax_office"]):
            problems.append("Kod urzędu skarbowego to 4 cyfry")
        if clean["birth_date"]:
            try:
                date.fromisoformat(clean["birth_date"])
            except ValueError:
                problems.append("Data urodzenia w formacie RRRR-MM-DD")
        if problems:
            raise ServiceError(*problems)
        self.profiles.save(clean)

    def _taxpayer(self) -> Taxpayer:
        values = self.profiles.get()
        seller = self.sellers.get()
        if seller is None or not values:
            raise ServiceError("Uzupełnij dane sprzedawcy oraz dane do JPK poniżej")
        return Taxpayer(
            nip=seller.nip.digits,
            full_name=seller.name,
            tax_office=values["tax_office"],
            first_name=values["first_name"],
            last_name=values["last_name"],
            birth_date=date.fromisoformat(values["birth_date"]),
            email=values["email"],
            voivodeship=values["voivodeship"],
            county=values["county"],
            commune=values["commune"],
            street=values.get("street", ""),
            house=values["house"],
            flat=values.get("flat", ""),
            city=values["city"],
            postal_code=values["postal_code"],
        )

    # -- documents -----------------------------------------------------------------------------
    @staticmethod
    def _sales(record: InvoiceRecord, *, need_ksef: bool = True) -> SalesDocument:
        invoice = record.invoice
        if need_ksef and not invoice.ksef_number:
            raise ServiceError(f"Faktura {invoice.number} nie ma numeru KSeF: najpierw ją wyślij")
        return SalesDocument(
            str(invoice.number),
            invoice.issue_date,
            invoice.sale_date,
            invoice.ksef_number or "",
            invoice.contractor.nip.digits,
            invoice.contractor.name,
            tuple(
                RateAmount(s.vat_rate.percent, s.vat_rate.label, s.net.amount, s.vat.amount)
                for s in invoice.totals.by_rate
            ),
        )

    @staticmethod
    def _purchases(overview: MonthOverview) -> list[PurchaseDocument]:
        result = []
        for line in overview.costs:
            cost = line.cost
            if cost.deductible_vat.is_zero():
                continue
            net = (cost.net.amount * line.effective_percent / 100).quantize(
                Decimal("0.01"), ROUND_HALF_UP
            )
            result.append(
                PurchaseDocument(
                    cost.number,
                    cost.issue_date,
                    cost.ksef_number,
                    cost.seller_nip,
                    cost.seller_name,
                    net,
                    cost.deductible_vat.amount,
                    received=cost.acquired_on,
                )
            )
        return result

    def _month(self, period: Period) -> tuple[list[SalesDocument], list[PurchaseDocument]]:
        overview = self.months.overview(period)
        records = sorted(overview.invoices, key=lambda r: str(r.invoice.number))
        return [self._sales(r) for r in records], self._purchases(overview)

    def vat_summary(self, period: Period) -> VatSummary:
        try:
            return summarize(*self._month(period), carried=self._carried(period))
        except JpkError as error:
            raise ServiceError(str(error)) from error

    def _carried(self, period: Period) -> int:
        """Whole zloty, as the previous declaration showed it."""
        return int(self.months.vat_carried(period).rounded(0).amount)

    @staticmethod
    def _checked(kind: str, name: str, content: bytes) -> JpkFile:
        problems = xsd.problems(kind, content)
        if problems:
            raise ServiceError("Plik nie przechodzi walidacji schematu:", *problems[:5])
        return JpkFile(name, content)

    # -- files ---------------------------------------------------------------------------------
    def v7m(self, period: Period, *, correction: bool = False) -> JpkFile:
        if period < FIRST_V7M3:
            raise ServiceError("JPK_V7M(3) obowiązuje od lutego 2026: wcześniejszych nie generuję")
        taxpayer = self._taxpayer()
        before = self.months.overview(period.previous)
        if before.invoices and before.revision is None:
            output = sum((r.invoice.totals.vat.amount for r in before.invoices), Decimal(0))
            deductible = sum((c.cost.deductible_vat.amount for c in before.costs), Decimal(0))
            if output < deductible:
                raise ServiceError(
                    "Poprzedni miesiąc ma nadwyżkę VAT do przeniesienia: najpierw go zaksięguj"
                )
        sales, purchases = self._month(period)
        if not sales and not purchases:
            raise ServiceError("W tym miesiącu nie ma żadnych dokumentów")
        try:
            content = build_v7m(
                taxpayer,
                period.year,
                period.month,
                sales,
                purchases,
                created_at=self.clock(),
                correction=correction,
                carried=self._carried(period),
            )
        except JpkError as error:
            raise ServiceError(str(error)) from error
        return self._checked("v7m", f"JPK_V7M_{period.year}-{period.month:02d}.xml", content)

    def ewp(self, year: int) -> JpkFile:
        taxpayer = self._taxpayer()
        default = self.months.rules().income_tax_rate
        rows: list[LedgerRow] = []
        for month in range(1, 13):
            for record in self.months.overview(Period(year, month)).invoices:
                invoice = record.invoice
                rows += [
                    LedgerRow(
                        invoice.issue_date,
                        invoice.sale_date,
                        str(invoice.number),
                        invoice.ksef_number or "",
                        invoice.contractor.nip.digits,
                        amount.amount,
                        rate,
                    )
                    for rate, amount in invoice.revenue_by_rate(default).items()
                    if not amount.is_zero()
                ]
        if not rows:
            raise ServiceError("W tym roku nie ma przychodów")
        rows.sort(key=lambda r: (r.revenue_date, r.number, r.rate))
        content = build_ewp(taxpayer, year, rows, created_at=self.clock())
        return self._checked("ewp", f"JPK_EWP_{year}.xml", content)

    def fa(self, start: Period, end: Period) -> JpkFile:
        """Every issued invoice with an issue date between the two months."""
        taxpayer = self._taxpayer()
        records = [
            r
            for r in self.months.invoices.search()
            if r.invoice.is_issued and start.first_day <= r.invoice.issue_date <= end.last_day
        ]
        records.sort(key=lambda r: (r.invoice.issue_date, str(r.invoice.number)))
        invoices = []
        for record in records:
            invoice = record.invoice
            if invoice.seller is None:
                raise ServiceError(f"Faktura {invoice.number} nie ma danych sprzedawcy")
            correction = invoice.correction
            before = correction.before if correction else ()
            invoices.append(
                FullInvoice(
                    self._sales(record, need_ksef=False),  # JPK_FA has no KSeF field
                    invoice.seller.name,
                    invoice.seller.address,
                    invoice.contractor.address,
                    tuple(
                        InvoiceRow(
                            ln.name,
                            ln.unit,
                            sign * ln.quantity,
                            ln.unit_net.amount,
                            sign * ln.net.amount,
                            ln.vat_rate.label,
                        )
                        for sign, lines in ((-1, before), (1, invoice.lines))
                        for ln in lines
                    ),
                    corrects=correction.original_number if correction else None,
                    correction_reason=correction.reason if correction else None,
                )
            )
        try:
            content = build_fa(
                taxpayer, start.first_day, end.last_day, invoices, created_at=self.clock()
            )
        except JpkError as error:
            raise ServiceError(str(error)) from error
        name = f"JPK_FA_{start.year}-{start.month:02d}_{end.year}-{end.month:02d}.xml"
        return self._checked("fa", name, content)
