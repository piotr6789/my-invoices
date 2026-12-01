"""Seller profile and contractors: validation and persistence orchestration."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from sqlalchemy.orm import Session

from myinvoices.db.repositories import (
    ContractorRecord,
    ContractorRepository,
    RepositoryError,
    SellerRepository,
)
from myinvoices.domain.contractor import Contractor, Nip
from myinvoices.domain.seller import SellerProfile
from myinvoices.services.errors import ServiceError


def parse_nip(text: str) -> Nip:
    try:
        return Nip.parse(text)
    except ValueError as error:
        raise ServiceError("NIP jest nieprawidłowy: sprawdź wszystkie 10 cyfr") from error


class SettingsService:
    def __init__(self, session: Session, clock: Callable[[], datetime]) -> None:
        self.sellers = SellerRepository(session)
        self.contractors = ContractorRepository(session)
        self.clock = clock

    # -- seller --------------------------------------------------------------------------------
    def seller(self) -> SellerProfile | None:
        return self.sellers.get()

    def save_seller(
        self,
        *,
        name: str,
        nip: str,
        address: str,
        phone: str,
        bank_name: str,
        swift: str,
        bank_account: str,
        payment_term_days: str,
    ) -> SellerProfile:
        problems: list[str] = []
        parsed_nip: Nip | None = None
        try:
            parsed_nip = parse_nip(nip)
        except ServiceError as error:
            problems.extend(error.messages)
        term = 14
        try:
            term = int(payment_term_days.strip())
        except ValueError:
            problems.append("Termin płatności musi być liczbą dni")
        if not name.strip():
            problems.append("Podaj nazwę sprzedawcy")
        if not address.strip():
            problems.append("Podaj adres sprzedawcy")
        if not bank_account.strip():
            problems.append("Podaj numer konta bankowego")
        if problems or parsed_nip is None:
            raise ServiceError(*problems)
        try:
            profile = SellerProfile(
                name.strip(),
                parsed_nip,
                address.strip(),
                phone.strip(),
                bank_name.strip(),
                swift.strip(),
                bank_account.strip(),
                term,
            )
        except ValueError as error:
            raise ServiceError(
                "Termin płatności musi mieścić się w przedziale 0-365 dni"
            ) from error
        self.sellers.save(profile)
        return profile

    # -- contractors ---------------------------------------------------------------------------
    def list_contractors(self) -> list[ContractorRecord]:
        return self.contractors.all()

    def get_contractor(self, contractor_id: int) -> ContractorRecord | None:
        return self.contractors.get(contractor_id)

    def _build_contractor(self, name: str, nip: str, address: str) -> Contractor:
        problems: list[str] = []
        parsed: Nip | None = None
        if not name.strip():
            problems.append("Podaj nazwę kontrahenta")
        try:
            parsed = parse_nip(nip)
        except ServiceError as error:
            problems.extend(error.messages)
        if not address.strip():
            problems.append("Podaj adres kontrahenta")
        if problems or parsed is None:
            raise ServiceError(*problems)
        return Contractor(name.strip(), parsed, address.strip())

    def add_contractor(self, name: str, nip: str, address: str) -> ContractorRecord:
        contractor = self._build_contractor(name, nip, address)
        try:
            return self.contractors.add(contractor, self.clock())
        except RepositoryError as error:
            raise ServiceError("Kontrahent o tym NIP już istnieje") from error

    def update_contractor(
        self, contractor_id: int, name: str, nip: str, address: str
    ) -> ContractorRecord:
        contractor = self._build_contractor(name, nip, address)
        try:
            return self.contractors.update(contractor_id, contractor)
        except RepositoryError as error:
            if "no contractor" in str(error):
                raise ServiceError("Nie znaleziono kontrahenta") from error
            raise ServiceError("Kontrahent o tym NIP już istnieje") from error

    def delete_contractor(self, contractor_id: int) -> None:
        try:
            self.contractors.delete(contractor_id)
        except RepositoryError as error:
            if "invoices" in str(error):
                raise ServiceError("Nie można usunąć kontrahenta, który ma faktury") from error
            raise ServiceError("Nie znaleziono kontrahenta") from error
