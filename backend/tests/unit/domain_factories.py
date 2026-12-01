"""Small builders shared by the domain tests (anonymized, synthetic data only)."""

from datetime import date
from decimal import Decimal

from myinvoices.domain.contractor import Contractor, Nip
from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.invoice import Invoice, InvoiceLine
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.domain.seller import SellerProfile
from myinvoices.domain.vat import VAT_23


def pln(value: str | int) -> Money:
    return Money.of(value, Currency.PLN)


def contractor() -> Contractor:
    first_nine = "123456321"
    control = Nip.checksum_digit(first_nine)
    assert control is not None
    return Contractor("Acme Sp. z o.o.", Nip(f"{first_nine}{control}"), "ul. Przykładowa 1")


def issued_invoice(
    period: Period, sequence: int = 1, hours: str = "176", rate: str = "120.00", extra: str = "4000"
) -> Invoice:
    day = period.last_day
    lines = (
        InvoiceLine("Rozwój", Decimal(hours), "godz.", pln(rate), VAT_23),
        InvoiceLine("Dyżury", Decimal(1), "szt.", pln(extra), VAT_23),
    )
    draft = Invoice(contractor(), day, day, 14, lines)
    return draft.issue(InvoiceNumber(sequence, period))


def cost_invoice(
    period: Period, ksef: str = "K1", net: str = "100.00", vat: str = "23.00", day: int = 3
) -> CostInvoice:
    return CostInvoice(
        ksef,
        "Telekom Demo S.A.",
        f"FV/{ksef}",
        date(period.year, period.month, day),
        pln(net),
        pln(vat),
    )


def seller() -> SellerProfile:
    control = Nip.checksum_digit("123456321")
    assert control is not None
    return SellerProfile(
        "Jan Przykładowy",
        Nip(f"123456321{control}"),
        "ul. Przykładowa 1, 00-000 Miasto",
        "",
        "Bank Demo S.A.",
        "",
        " ".join(["00"] + ["0000"] * 6),
    )
