"""Polish VAT rates as an explicit value type (no magic numbers in calculations)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from myinvoices.domain.money import Money


@dataclass(frozen=True, slots=True)
class VatRate:
    """A VAT rate such as 23%. ``label`` is what an invoice shows ("23%", "zw", "np")."""

    label: str
    percent: Decimal

    def __post_init__(self) -> None:
        if not isinstance(self.percent, Decimal):
            raise TypeError("percent must be Decimal")
        if not Decimal(0) <= self.percent <= Decimal(100):
            raise ValueError("VAT percent must be between 0 and 100")

    @classmethod
    def standard(cls, percent: int) -> VatRate:
        return cls(f"{percent}%", Decimal(percent))

    def on(self, net: Money) -> Money:
        """VAT amount for a net amount, rounded half-up to full grosz."""
        return (net * self.percent / Decimal(100)).rounded(2)


VAT_23 = VatRate.standard(23)
VAT_8 = VatRate.standard(8)
VAT_5 = VatRate.standard(5)
VAT_0 = VatRate.standard(0)
VAT_EXEMPT = VatRate("zw", Decimal(0))  # exempt; shown as "zw" on the invoice

# The rates offered in the invoice editor, keyed by their label.
VAT_RATES: dict[str, VatRate] = {r.label: r for r in (VAT_23, VAT_8, VAT_5, VAT_0, VAT_EXEMPT)}
