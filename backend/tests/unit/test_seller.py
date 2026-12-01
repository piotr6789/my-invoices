from datetime import date

import pytest

from myinvoices.domain.contractor import Nip
from myinvoices.domain.invoice import Invoice, InvoiceError
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.domain.seller import SellerProfile
from tests.unit.domain_factories import contractor, issued_invoice


def nip() -> Nip:
    control = Nip.checksum_digit("123456321")
    assert control is not None
    return Nip(f"123456321{control}")


def profile(**overrides: object) -> SellerProfile:
    values: dict[str, object] = {
        "name": "Jan Przykładowy",
        "nip": nip(),
        "address": "ul. Przykładowa 1",
        "phone": "",
        "bank_name": "Bank Demo",
        "swift": "",
        "bank_account": "demo-account",
    }
    return SellerProfile(**(values | overrides))  # type: ignore[arg-type]


def test_valid_profile_has_a_default_payment_term() -> None:
    assert profile().payment_term_days == 14


@pytest.mark.parametrize(
    ("field", "message"),
    [("name", "name"), ("address", "address"), ("bank_account", "bank account")],
)
def test_required_fields(field: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        profile(**{field: "  "})


@pytest.mark.parametrize("days", [-1, 366])
def test_payment_term_range(days: int) -> None:
    with pytest.raises(ValueError, match="payment term"):
        profile(payment_term_days=days)


def test_seller_snapshot_can_be_attached_to_drafts_only() -> None:
    draft = Invoice(
        contractor(),
        date(2026, 10, 30),
        date(2026, 10, 30),
        14,
        issued_invoice(Period(2026, 10)).lines,
    )
    with_seller = draft.with_seller(profile())
    assert with_seller.seller == profile()
    issued = with_seller.issue(InvoiceNumber(1, Period(2026, 10)))
    with pytest.raises(InvoiceError, match="immutable"):
        issued.with_seller(profile(name="Zmiana"))
