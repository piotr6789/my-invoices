"""Which cost invoices count towards tax: the "Settle" switch on the cost list.

Precedence of the VAT deduction percentage: the invoice's own override, then the seller rule, then
the default. Switching an invoice off sets its own override to 0; "all from this seller" stores a
0% seller rule so later invoices follow it. Booked months notice the change through the booking
fingerprint, which includes the deduction percentage.
"""

from __future__ import annotations

from decimal import Decimal

from sqlalchemy.orm import Session

from myinvoices.db.repositories import CostRecord, CostRepository
from myinvoices.db.tax_repositories import DeductionRuleRepository, TaxSettingsRepository
from myinvoices.integrations.ksef.fa3_parser import vat_of_lines_named
from myinvoices.services.errors import ServiceError

ZERO = Decimal(0)
FULL = Decimal(100)


def without_excluded_lines(record: CostRecord, percent: Decimal, fragment: str) -> Decimal:
    """``percent`` scaled down so that the lines named like ``fragment`` are not deducted."""
    vat = record.cost.vat.amount
    if not fragment or vat <= 0:
        return percent
    excluded = min(vat_of_lines_named(record.xml, fragment), vat)
    if not excluded:
        return percent
    return (percent * (vat - excluded) / vat).quantize(Decimal("0.0001"))


class CostDeductionService:
    def __init__(self, session: Session) -> None:
        self.costs = CostRepository(session)
        self.rules = DeductionRuleRepository(session)
        self.settings = TaxSettingsRepository(session)

    def effective(self, record: CostRecord) -> Decimal:
        return self.percents([record])[record.cost.ksef_number]

    def percents(self, records: list[CostRecord]) -> dict[str, Decimal]:
        """Effective deduction percentage per KSeF number, for the cost list."""
        by_seller = self.rules.all()
        excluded = self.rules.excluded_lines()
        default = self.settings.get()[1]
        return {
            r.cost.ksef_number: (
                r.deduction_override
                if r.deduction_override is not None
                else without_excluded_lines(
                    r,
                    by_seller.get(r.cost.seller_nip, default),
                    excluded.get(r.cost.seller_nip, ""),
                )
            )
            for r in records
        }

    def _record(self, ksef_number: str) -> CostRecord:
        record = self.costs.get_by_ksef(ksef_number)
        if record is None:
            raise ServiceError("Nie znaleziono faktury kosztowej")
        return record

    def set_included(self, ksef_number: str, included: bool) -> None:
        """Switch one invoice off (0% deduction) or back on."""
        self._record(ksef_number)  # raises when unknown
        if not included:
            self.costs.set_deduction(ksef_number, ZERO)
            return
        self.costs.set_deduction(ksef_number, None)  # fall back to the seller rule / default
        if self.effective(self._record(ksef_number)) == ZERO:
            self.costs.set_deduction(ksef_number, FULL)  # explicitly counted despite a 0% rule

    def exclude_seller(self, ksef_number: str) -> None:
        """Never deduct VAT from this seller: a 0% seller rule, the invoice follows it."""
        record = self._record(ksef_number)
        nip = record.cost.seller_nip
        if not nip:
            raise ServiceError("Faktura nie ma NIP sprzedawcy, ustaw odliczenie na fakturze")
        self.rules.set(nip, ZERO, "Nie rozliczany (ustawione na liście kosztów)")
        self.costs.set_deduction(ksef_number, None)
