from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from myinvoices.domain.contractor import Nip
from myinvoices.domain.invoice import InvoiceStatus
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.services.errors import ServiceError
from myinvoices.services.invoicing import InvoiceInput, InvoicingService, LineInput
from myinvoices.services.settings import SettingsService

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def clock() -> datetime:
    return NOW


def valid_nip(first_nine: str) -> str:
    control = Nip.checksum_digit(first_nine)
    assert control is not None
    return f"{first_nine}{control}"


SELLER = {
    "name": "Jan Przykładowy",
    "nip": valid_nip("123456321"),
    "address": "ul. Przykładowa 1",
    "phone": "000",
    "bank_name": "Bank Demo",
    "swift": "DEMOPLPP",
    "bank_account": "demo-account",
    "payment_term_days": "14",
}


@pytest.fixture
def settings_service(db_session: Session) -> SettingsService:
    return SettingsService(db_session, clock)


@pytest.fixture
def invoicing(db_session: Session) -> InvoicingService:
    return InvoicingService(db_session, clock)


def add_acme(settings_service: SettingsService) -> int:
    return settings_service.add_contractor("Acme Sp. z o.o.", valid_nip("234567891"), "ul. 1").id


def hours_invoice(contractor_id: int, day: date, hours: str = "168") -> InvoiceInput:
    return InvoiceInput(
        contractor_id,
        day,
        day,
        14,
        (
            LineInput("Rozwój oprogramowania", Decimal(hours), "godz.", Decimal("120"), "23%"),
            LineInput("Dyżury programistyczne", Decimal(1), "szt.", Decimal("4000"), "23%"),
        ),
    )


# ---- settings ----------------------------------------------------------------------------------


def test_seller_profile_is_validated_and_saved(settings_service: SettingsService) -> None:
    assert settings_service.seller() is None
    profile = settings_service.save_seller(**SELLER)
    assert profile.name == "Jan Przykładowy"
    assert settings_service.seller() == profile


def test_seller_validation_reports_every_problem(settings_service: SettingsService) -> None:
    bad = SELLER | {
        "name": " ",
        "nip": "123",
        "address": "",
        "bank_account": "",
        "payment_term_days": "x",
    }
    with pytest.raises(ServiceError) as caught:
        settings_service.save_seller(**bad)
    messages = " | ".join(caught.value.messages)
    assert "NIP" in messages
    assert "nazwę" in messages
    assert "adres" in messages
    assert "konta" in messages
    assert "liczbą dni" in messages


def test_seller_payment_term_must_be_in_range(settings_service: SettingsService) -> None:
    with pytest.raises(ServiceError, match="0-365"):
        settings_service.save_seller(**(SELLER | {"payment_term_days": "400"}))


def test_contractor_lifecycle_with_polish_messages(settings_service: SettingsService) -> None:
    acme = settings_service.add_contractor(" Acme ", f"PL {valid_nip('234567891')}", " ul. 1 ")
    assert acme.contractor.name == "Acme"
    assert [r.id for r in settings_service.list_contractors()] == [acme.id]
    assert settings_service.get_contractor(acme.id) == acme
    with pytest.raises(ServiceError, match="już istnieje"):
        settings_service.add_contractor("Inna", valid_nip("234567891"), "x")
    with pytest.raises(ServiceError) as caught:
        settings_service.add_contractor("", "1", "")
    assert len(caught.value.messages) == 3
    updated = settings_service.update_contractor(acme.id, "Acme 2", valid_nip("234567891"), "ul. 2")
    assert updated.contractor.address == "ul. 2"
    other = settings_service.add_contractor("Globex", valid_nip("345678912"), "ul. 3")
    with pytest.raises(ServiceError, match="już istnieje"):
        settings_service.update_contractor(other.id, "Globex", valid_nip("234567891"), "ul. 3")
    with pytest.raises(ServiceError, match="Nie znaleziono"):
        settings_service.update_contractor(999, "X", valid_nip("234567891"), "y")
    settings_service.delete_contractor(other.id)
    with pytest.raises(ServiceError, match="Nie znaleziono"):
        settings_service.delete_contractor(other.id)


# ---- invoicing ---------------------------------------------------------------------------------


def test_starting_point_is_blank_for_a_new_contractor_then_copies_last_month(
    settings_service: SettingsService, invoicing: InvoicingService
) -> None:
    settings_service.save_seller(**(SELLER | {"payment_term_days": "21"}))
    acme = add_acme(settings_service)
    blank = invoicing.starting_point(acme, date(2026, 10, 30))
    assert blank.payment_term_days == 21
    assert blank.lines[0].name == "Rozwój oprogramowania"
    assert blank.lines[0].unit_net == 0

    invoicing.create_draft(hours_invoice(acme, date(2026, 10, 30)))
    copied = invoicing.starting_point(acme, date(2026, 11, 30))
    assert copied.issue_date == date(2026, 11, 30)
    assert [ln.name for ln in copied.lines] == ["Rozwój oprogramowania", "Dyżury programistyczne"]
    assert copied.lines[0].unit_net == Decimal("120.00")
    assert copied.lines[0].quantity == Decimal(168)
    assert copied.payment_term_days == 14

    with pytest.raises(ServiceError, match="Nie znaleziono"):
        invoicing.starting_point(999, date(2026, 11, 30))


def test_draft_is_validated_with_polish_messages(
    settings_service: SettingsService, invoicing: InvoicingService
) -> None:
    acme = add_acme(settings_service)
    base = hours_invoice(acme, date(2026, 10, 30))
    bad_line = LineInput("", Decimal(0), "szt.", Decimal(-1), "23%")
    with pytest.raises(ServiceError) as caught:
        invoicing.create_draft(InvoiceInput(acme, base.issue_date, base.sale_date, -1, (bad_line,)))
    text = " | ".join(caught.value.messages)
    assert "Pozycja 1" in text
    assert "Termin płatności" in text
    with pytest.raises(ServiceError, match="co najmniej jedną"):
        invoicing.create_draft(InvoiceInput(acme, base.issue_date, base.sale_date, 14, ()))
    with pytest.raises(ServiceError, match="Wybierz kontrahenta"):
        invoicing.create_draft(hours_invoice(999, date(2026, 10, 30)))


def test_issuing_numbers_invoices_per_month_and_locks_them(
    settings_service: SettingsService, invoicing: InvoicingService
) -> None:
    settings_service.save_seller(**SELLER)
    acme = add_acme(settings_service)
    first = invoicing.create_draft(hours_invoice(acme, date(2026, 10, 30)))
    second = invoicing.create_draft(hours_invoice(acme, date(2026, 10, 31), "100"))
    november = invoicing.create_draft(hours_invoice(acme, date(2026, 11, 30)))

    assert str(invoicing.issue(first.id).invoice.number) == "1/10/2026"
    assert str(invoicing.issue(second.id).invoice.number) == "2/10/2026"
    assert str(invoicing.issue(november.id).invoice.number) == "1/11/2026"
    issued = invoicing.get(first.id)
    assert issued is not None
    assert issued.invoice.status is InvoiceStatus.ISSUED
    assert issued.issued_at == NOW
    assert issued.invoice.totals.net == Money.of("24160.00", Currency.PLN)

    with pytest.raises(ServiceError, match="już wystawiona"):
        invoicing.issue(first.id)
    with pytest.raises(ServiceError, match="nie można zmieniać"):
        invoicing.update_draft(first.id, hours_invoice(acme, date(2026, 10, 30)))
    with pytest.raises(ServiceError, match="nie można zmieniać"):
        invoicing.delete_draft(first.id)
    with pytest.raises(ServiceError, match="Nie znaleziono faktury"):
        invoicing.issue(999)


def test_issue_requires_the_seller_profile(
    settings_service: SettingsService, invoicing: InvoicingService
) -> None:
    acme = add_acme(settings_service)
    draft = invoicing.create_draft(hours_invoice(acme, date(2026, 10, 30)))
    assert draft.invoice.seller is None
    with pytest.raises(ServiceError, match="dane sprzedawcy"):
        invoicing.issue(draft.id)


def test_issue_freezes_fresh_seller_and_buyer_snapshots(
    settings_service: SettingsService, invoicing: InvoicingService
) -> None:
    acme = add_acme(settings_service)
    draft = invoicing.create_draft(hours_invoice(acme, date(2026, 10, 30)))
    settings_service.save_seller(**SELLER)
    settings_service.update_contractor(acme, "Acme Nowa Nazwa", valid_nip("234567891"), "ul. 9")
    issued = invoicing.issue(draft.id)
    assert issued.invoice.contractor.name == "Acme Nowa Nazwa"
    assert issued.invoice.seller is not None
    settings_service.update_contractor(acme, "Jeszcze Inna", valid_nip("234567891"), "ul. 10")
    again = invoicing.get(draft.id)
    assert again is not None
    assert again.invoice.contractor.name == "Acme Nowa Nazwa"


def test_drafts_can_be_updated_and_deleted(
    settings_service: SettingsService, invoicing: InvoicingService
) -> None:
    acme = add_acme(settings_service)
    draft = invoicing.create_draft(hours_invoice(acme, date(2026, 10, 30)))
    changed = invoicing.update_draft(draft.id, hours_invoice(acme, date(2026, 10, 30), "10"))
    assert changed.invoice.lines[0].quantity == Decimal(10)
    invoicing.delete_draft(draft.id)
    assert invoicing.get(draft.id) is None
    with pytest.raises(ServiceError, match="Nie znaleziono faktury"):
        invoicing.delete_draft(draft.id)


def test_search_and_month_list(
    settings_service: SettingsService, invoicing: InvoicingService
) -> None:
    settings_service.save_seller(**SELLER)
    acme = add_acme(settings_service)
    globex = settings_service.add_contractor("Globex", valid_nip("345678912"), "ul. 2").id
    oct_draft = invoicing.create_draft(hours_invoice(acme, date(2026, 10, 30)))
    invoicing.issue(oct_draft.id)
    invoicing.create_draft(hours_invoice(globex, date(2026, 11, 30)))
    assert len(invoicing.search()) == 2
    assert len(invoicing.search(period=Period(2026, 10))) == 1
    assert len(invoicing.search(contractor_id=globex)) == 1
    assert len(invoicing.search(status="issued")) == 1
    assert list(invoicing.months_with_invoices()) == [Period(2026, 11), Period(2026, 10)]
