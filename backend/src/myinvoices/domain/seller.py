"""The owner's own company data printed on every invoice (the seller)."""

from __future__ import annotations

from dataclasses import dataclass

from myinvoices.domain.contractor import Nip


@dataclass(frozen=True, slots=True)
class SellerProfile:
    """Seller identity, bank account and defaults. Stored locally, snapshotted on each invoice."""

    name: str
    nip: Nip
    address: str
    phone: str
    bank_name: str
    swift: str
    bank_account: str
    payment_term_days: int = 14

    def __post_init__(self) -> None:
        for label, value in (
            ("name", self.name),
            ("address", self.address),
            ("bank account", self.bank_account),
        ):
            if not value.strip():
                raise ValueError(f"seller {label} is required")
        if not 0 <= self.payment_term_days <= 365:
            raise ValueError("payment term must be between 0 and 365 days")
