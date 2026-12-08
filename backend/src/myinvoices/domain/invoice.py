"""Sales invoices: lines, VAT totals per rate, issuing and the reusable template.

Rounding (docs/03-calculations.md): line net = quantity x unit net price rounded half-up to the
grosz. The invoice VAT can be computed by two methods (:class:`VatMethod`) that may differ by a
grosz or two on invoices with fractional line VAT. The default, ``SUM_OF_LINES``, is **verified**
against inFakt (owner's test invoice); the other is kept as an option. Gross = net + VAT.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from enum import StrEnum

from myinvoices.domain.amount_in_words import amount_in_words
from myinvoices.domain.contractor import Contractor
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.domain.seller import SellerProfile
from myinvoices.domain.vat import VatRate

PLN = Currency.PLN


class InvoiceError(ValueError):
    """An invoice operation that is not allowed in the invoice's current state."""


class VatMethod(StrEnum):
    """How the invoice VAT is derived from its lines."""

    PER_RATE_SUM = "per_rate_sum"  # VAT = rate x (sum of line nets of that rate), rounded once
    SUM_OF_LINES = "sum_of_lines"  # VAT = sum of every line's own rounded VAT


# inFakt sums the VAT of the individual lines (owner's check: 2 x 10,10 net at 23% -> 4,64).
DEFAULT_VAT_METHOD = VatMethod.SUM_OF_LINES


class InvoiceStatus(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"


@dataclass(frozen=True, slots=True)
class InvoiceLine:
    name: str
    quantity: Decimal
    unit: str
    unit_net: Money
    vat_rate: VatRate
    # Lump-sum income tax rate of this line in percent (inFakt sets it per line).
    # None = the rate from the tax rules. Only the monthly income tax uses it.
    income_tax_rate: Decimal | None = None

    def __post_init__(self) -> None:
        if self.income_tax_rate is not None and not (
            isinstance(self.income_tax_rate, Decimal) and Decimal(0) <= self.income_tax_rate <= 100
        ):
            raise ValueError("income_tax_rate must be a Decimal between 0 and 100")
        if not self.name.strip():
            raise ValueError("line name is required")
        if not isinstance(self.quantity, Decimal):
            raise TypeError("quantity must be Decimal")
        # Zero is meaningful only as the state a correction leaves behind (see Invoice.issue).
        if self.quantity < 0:
            raise ValueError("quantity must be positive")

    @property
    def net(self) -> Money:
        return (self.unit_net * self.quantity).rounded(2)

    @property
    def vat(self) -> Money:
        """The line's own VAT, for display; invoice totals use the per-rate method."""
        return self.vat_rate.on(self.net)

    @property
    def gross(self) -> Money:
        return self.net + self.vat


@dataclass(frozen=True, slots=True)
class RateSummary:
    vat_rate: VatRate
    net: Money
    vat: Money

    @property
    def gross(self) -> Money:
        return self.net + self.vat


@dataclass(frozen=True, slots=True)
class InvoiceTotals:
    net: Money
    vat: Money
    by_rate: tuple[RateSummary, ...]

    @property
    def gross(self) -> Money:
        return self.net + self.vat


def compute_totals(
    lines: Sequence[InvoiceLine], method: VatMethod = DEFAULT_VAT_METHOD
) -> InvoiceTotals:
    """Net, VAT and gross per VAT rate and overall, rates ordered from highest to lowest."""
    nets: dict[VatRate, Money] = {}
    line_vats: dict[VatRate, Money] = {}
    for line in lines:
        nets[line.vat_rate] = nets.get(line.vat_rate, Money.zero(PLN)) + line.net
        line_vats[line.vat_rate] = line_vats.get(line.vat_rate, Money.zero(PLN)) + line.vat
    summaries = tuple(
        RateSummary(
            rate, net, rate.on(net) if method is VatMethod.PER_RATE_SUM else line_vats[rate]
        )
        for rate, net in sorted(nets.items(), key=lambda item: (-item[0].percent, item[0].label))
    )
    return InvoiceTotals(
        net=Money.sum((s.net for s in summaries), PLN),
        vat=Money.sum((s.vat for s in summaries), PLN),
        by_rate=summaries,
    )


def difference(after: InvoiceTotals, before: InvoiceTotals) -> InvoiceTotals:
    """What a correction changes: the new totals minus the previous ones, per VAT rate."""
    zero = Money.zero(PLN)
    new = {s.vat_rate: s for s in after.by_rate}
    old = {s.vat_rate: s for s in before.by_rate}
    summaries = []
    for rate in sorted({*new, *old}, key=lambda r: (-r.percent, r.label)):
        net = (new[rate].net if rate in new else zero) - (old[rate].net if rate in old else zero)
        vat = (new[rate].vat if rate in new else zero) - (old[rate].vat if rate in old else zero)
        summaries.append(RateSummary(rate, net, vat))
    return InvoiceTotals(after.net - before.net, after.vat - before.vat, tuple(summaries))


@dataclass(frozen=True, slots=True)
class Correction:
    """What a correcting invoice corrects. The invoice's own lines are the state *after* it."""

    original_number: str
    original_issue_date: date
    original_ksef_number: str | None
    reason: str
    before: tuple[InvoiceLine, ...]
    # The month it counts in: the original's for a mistake, the issue month for a later change.
    accounting: Period

    def __post_init__(self) -> None:
        if not self.reason.strip():
            raise ValueError("a correction needs a reason")


@dataclass(frozen=True, slots=True)
class Invoice:
    contractor: Contractor
    issue_date: date
    sale_date: date
    payment_term_days: int
    lines: tuple[InvoiceLine, ...]
    number: InvoiceNumber | None = None
    status: InvoiceStatus = InvoiceStatus.DRAFT
    ksef_number: str | None = None
    vat_method: VatMethod = DEFAULT_VAT_METHOD
    seller: SellerProfile | None = None
    correction: Correction | None = None

    def __post_init__(self) -> None:
        if self.payment_term_days < 0:
            raise ValueError("payment term must not be negative")
        if self.status is InvoiceStatus.ISSUED and self.number is None:
            raise ValueError("an issued invoice needs a number")

    @property
    def totals(self) -> InvoiceTotals:
        """The invoice's effect: for a correction only the difference it makes."""
        totals = compute_totals(self.lines, self.vat_method)
        if self.correction is None:
            return totals
        return difference(totals, compute_totals(self.correction.before, self.vat_method))

    def revenue_by_rate(self, default: Decimal) -> dict[Decimal, Money]:
        """Net revenue per lump-sum rate (``default`` for lines without their own)."""
        revenue: dict[Decimal, Money] = {}
        before = self.correction.before if self.correction else ()
        for sign, lines in ((1, self.lines), (-1, before)):
            for line in lines:
                rate = line.income_tax_rate if line.income_tax_rate is not None else default
                net = line.net if sign > 0 else -line.net
                revenue[rate] = revenue.get(rate, Money.zero(PLN)) + net
        return revenue

    @property
    def due_date(self) -> date:
        return self.issue_date + timedelta(days=self.payment_term_days)

    @property
    def period(self) -> Period:
        """The accounting month: that of the earlier of the sale and issue dates, unless a
        correction says otherwise. Revenue arises when the service is performed, at the latest
        when invoiced; an invoice dated back to the month of the work stays in it even if the
        sale date was left at today."""
        if self.correction is not None:
            return self.correction.accounting
        return Period.of(min(self.sale_date, self.issue_date))

    @property
    def is_issued(self) -> bool:
        return self.status is InvoiceStatus.ISSUED

    @property
    def total_in_words(self) -> str:
        return amount_in_words(self.totals.gross)

    def _require_draft(self) -> None:
        if self.is_issued:
            raise InvoiceError("an issued invoice is immutable; issue a correction instead")

    def with_lines(self, lines: Sequence[InvoiceLine]) -> Invoice:
        self._require_draft()
        return replace(self, lines=tuple(lines))

    def issue(self, number: InvoiceNumber) -> Invoice:
        """Lock the invoice under ``number``. The number must belong to the issue month."""
        self._require_draft()
        if not self.lines:
            raise InvoiceError("cannot issue an invoice without lines")
        if self.correction is None and any(line.quantity == 0 for line in self.lines):
            raise InvoiceError("quantity must be positive")
        issued_in = Period.of(self.issue_date)
        if number.period != issued_in:
            raise InvoiceError(f"number {number} does not match issue month {issued_in}")
        if number.correction != (self.correction is not None):
            raise InvoiceError("only a correction gets a correction number")
        if self.correction is not None and self.lines == self.correction.before:
            raise InvoiceError("the correction changes nothing")
        return replace(self, number=number, status=InvoiceStatus.ISSUED)

    def with_seller(self, seller: SellerProfile) -> Invoice:
        """Attach a snapshot of the seller data (drafts only; frozen once issued)."""
        self._require_draft()
        return replace(self, seller=seller)

    def with_ksef_number(self, ksef_number: str) -> Invoice:
        if not self.is_issued:
            raise InvoiceError("only an issued invoice can get a KSeF number")
        return replace(self, ksef_number=ksef_number)


@dataclass(frozen=True, slots=True)
class TemplateLine:
    name: str
    unit: str
    unit_net: Money
    vat_rate: VatRate
    default_quantity: Decimal
    income_tax_rate: Decimal | None = None


@dataclass(frozen=True, slots=True)
class InvoiceTemplate:
    """What stays the same month to month: the contractor, the lines and their prices.

    Each month only the quantities (hours) and, if needed, prices and rates change.
    """

    contractor: Contractor
    lines: tuple[TemplateLine, ...]
    payment_term_days: int = 14
    vat_method: VatMethod = DEFAULT_VAT_METHOD

    @classmethod
    def from_invoice(cls, invoice: Invoice) -> InvoiceTemplate:
        """ "Copy last month": reuse an earlier invoice's contractor, lines and prices."""
        return cls(
            invoice.contractor,
            tuple(
                TemplateLine(
                    ln.name, ln.unit, ln.unit_net, ln.vat_rate, ln.quantity, ln.income_tax_rate
                )
                for ln in invoice.lines
            ),
            invoice.payment_term_days,
            invoice.vat_method,
        )

    def create_draft(
        self,
        issue_date: date,
        *,
        quantities: Mapping[int, Decimal] | None = None,
        sale_date: date | None = None,
        seller: SellerProfile | None = None,
    ) -> Invoice:
        """A draft for ``issue_date``; ``quantities`` overrides default quantities by line index."""
        overrides = quantities or {}
        unknown = set(overrides) - set(range(len(self.lines)))
        if unknown:
            raise ValueError(f"no such template lines: {sorted(unknown)}")
        lines = tuple(
            InvoiceLine(
                ln.name,
                overrides.get(i, ln.default_quantity),
                ln.unit,
                ln.unit_net,
                ln.vat_rate,
                ln.income_tax_rate,
            )
            for i, ln in enumerate(self.lines)
        )
        return Invoice(
            self.contractor,
            issue_date,
            sale_date or issue_date,
            self.payment_term_days,
            lines,
            vat_method=self.vat_method,
            seller=seller,
        )
