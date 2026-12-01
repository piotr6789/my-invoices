"""Synthetic demo data (DEMO_MODE): two buyers and a year of invoices, written to a separate
demo database so it can never mix with the owner's real data.

Everything here is invented: generic company names, NIPs with valid checksums that belong to no
one, round figures. It lets the screens, screenshots and the README show a realistic year.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy.orm import Session

from myinvoices.domain.contractor import Nip
from myinvoices.services.invoicing import InvoiceInput, InvoicingService, LineInput
from myinvoices.services.settings import SettingsService

DEMO_YEAR = 2026
LAST_DEMO_MONTH = 11


def _nip(first_nine: str) -> str:
    control = Nip.checksum_digit(first_nine)
    if control is None:  # pragma: no cover - the fixed prefixes below are valid
        raise ValueError("invalid demo NIP prefix")
    return f"{first_nine}{control}"


def _demo_account() -> str:
    """A clearly fake account number, assembled at runtime (never a literal in the repo)."""
    return " ".join(["00"] + ["0000"] * 6)


def _line(name: str, quantity: int, unit: str, price: str) -> LineInput:
    return LineInput(name, Decimal(quantity), unit, Decimal(price), "23%")


def seed_demo(session: Session, clock: Callable[[], datetime]) -> bool:
    """Fill an empty database with demo data. Returns False when there was already data."""
    settings = SettingsService(session, clock)
    invoicing = InvoicingService(session, clock)
    if settings.list_contractors() or settings.seller() is not None:
        return False

    settings.save_seller(
        name="Jan Przykładowy",
        nip=_nip("123456321"),
        address="ul. Przykładowa 1, 00-000 Miasto",
        phone="000000000",
        bank_name="Bank Demo S.A.",
        swift="DEMOPLPP",
        bank_account=_demo_account(),
        payment_term_days="14",
    )
    acme = settings.add_contractor(
        "Acme Sp. z o.o.", _nip("234567891"), "ul. Testowa 2, 00-001 Miasto"
    ).id
    globex = settings.add_contractor(
        "Globex S.A.", _nip("345678912"), "ul. Inna 3, 00-002 Miasto"
    ).id

    for month in range(1, LAST_DEMO_MONTH + 1):
        issued_on = date(DEMO_YEAR, month, calendar.monthrange(DEMO_YEAR, month)[1])
        lines = [_line("Rozwój oprogramowania", 152 + (month * 13) % 28, "godz.", "130.00")]
        if month % 2 == 1:
            lines.append(_line("Dyżury programistyczne", 1, "szt.", "3500.00"))
        invoicing_input = InvoiceInput(acme, issued_on, issued_on, 14, tuple(lines))
        invoicing.issue(invoicing.create_draft(invoicing_input).id)
        if month % 3 == 0:
            extra = InvoiceInput(
                globex, issued_on, issued_on, 14, (_line("Konsultacje", 20, "godz.", "160.00"),)
            )
            invoicing.issue(invoicing.create_draft(extra).id)
    return True
