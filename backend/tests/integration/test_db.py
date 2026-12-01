from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from myinvoices.db.base import Base, DecimalText, UtcDateTime
from myinvoices.db.repositories import (
    ContractorRepository,
    InvoiceFilter,
    InvoiceRepository,
    RepositoryError,
    SellerRepository,
)
from myinvoices.db.session import (
    alembic_config,
    make_engine,
    make_session_factory,
    run_migrations,
    session_scope,
)
from myinvoices.domain.contractor import Contractor, Nip
from myinvoices.domain.invoice import Invoice, InvoiceLine, InvoiceStatus, VatMethod
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.numbering import InvoiceNumber
from myinvoices.domain.period import Period
from myinvoices.domain.seller import SellerProfile
from myinvoices.domain.vat import VAT_8, VAT_23

NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def nip(first_nine: str) -> Nip:
    control = Nip.checksum_digit(first_nine)
    assert control is not None
    return Nip(f"{first_nine}{control}")


def seller() -> SellerProfile:
    return SellerProfile(
        "Jan Przykładowy",
        nip("123456321"),
        "ul. Przykładowa 1, 00-000 Miasto",
        "000000000",
        "Bank Demo S.A.",
        "DEMOPLPP",
        "demo-account-1",
    )


def contractor(name: str = "Acme Sp. z o.o.", first_nine: str = "234567891") -> Contractor:
    return Contractor(name, nip(first_nine), "ul. Testowa 2")


def lines() -> tuple[InvoiceLine, ...]:
    return (
        InvoiceLine("Rozwój", Decimal("7.5"), "godz.", Money.of("120.00", Currency.PLN), VAT_23),
        InvoiceLine("Dyżury", Decimal(1), "szt.", Money.of("4000", Currency.PLN), VAT_8),
    )


def draft(day: date = date(2026, 10, 30), buyer: Contractor | None = None) -> Invoice:
    return Invoice(buyer or contractor(), day, day, 14, lines(), seller=seller())


def number(sequence: int = 1, month: int = 10) -> InvoiceNumber:
    return InvoiceNumber(sequence, Period(2026, month))


def test_migrations_create_the_schema_and_match_the_models(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "m.sqlite3")
    run_migrations(engine)
    tables = set(inspect(engine).get_table_names())
    assert {"seller_profile", "contractors", "invoices", "invoice_lines"} <= tables
    with engine.connect() as connection:
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_type": True}), Base.metadata
        )
    assert diff == []


def test_migrations_are_idempotent_and_reversible(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "m.sqlite3")
    run_migrations(engine)
    run_migrations(engine)
    command.downgrade(alembic_config(engine), "base")
    assert "invoices" not in inspect(engine).get_table_names()
    run_migrations(engine)
    assert "invoices" in inspect(engine).get_table_names()


def test_sqlite_enforces_foreign_keys(db_session: Session) -> None:
    assert db_session.execute(text("PRAGMA foreign_keys")).scalar() == 1


def test_decimal_text_is_exact_and_rejects_floats() -> None:
    column = DecimalText(40)
    assert column.process_bind_param(Decimal("0.10"), None) == "0.10"  # type: ignore[arg-type]
    assert column.process_result_value("0.10", None) == Decimal("0.10")  # type: ignore[arg-type]
    assert column.process_bind_param(None, None) is None  # type: ignore[arg-type]
    assert column.process_result_value(None, None) is None  # type: ignore[arg-type]
    with pytest.raises(TypeError):
        column.process_bind_param(0.1, None)  # type: ignore[arg-type]


def test_session_scope_commits_and_rolls_back(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "s.sqlite3")
    run_migrations(engine)
    factory = make_session_factory(engine)
    with session_scope(factory) as session:
        SellerRepository(session).save(seller())
    with session_scope(factory) as session:
        assert SellerRepository(session).get() is not None

    def failing_unit_of_work() -> None:
        with session_scope(factory) as session:
            ContractorRepository(session).add(contractor(), NOW)
            raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        failing_unit_of_work()
    with session_scope(factory) as session:
        assert ContractorRepository(session).all() == []


def test_seller_is_a_singleton_that_can_be_updated(db_session: Session) -> None:
    repo = SellerRepository(db_session)
    assert repo.get() is None
    repo.save(seller())
    assert repo.get() == seller()
    changed = SellerProfile(
        "Inna Firma", nip("123456321"), "ul. Nowa 3", "", "", "", "acc", payment_term_days=30
    )
    repo.save(changed)
    assert repo.get() == changed


def test_contractor_crud_and_unique_nip(db_session: Session) -> None:
    repo = ContractorRepository(db_session)
    acme = repo.add(contractor(), NOW)
    globex = repo.add(contractor("Globex S.A.", "345678912"), NOW)
    assert [r.contractor.name for r in repo.all()] == ["Acme Sp. z o.o.", "Globex S.A."]
    assert repo.get(acme.id) == acme
    assert repo.find_by_nip(globex.contractor.nip) == globex
    assert repo.get(999) is None
    with pytest.raises(RepositoryError, match="already exists"):
        repo.add(contractor("Duplicate"), NOW)
    renamed = repo.update(acme.id, contractor("Acme Nowa Nazwa"))
    assert renamed.contractor.name == "Acme Nowa Nazwa"
    with pytest.raises(RepositoryError, match="already exists"):
        repo.update(acme.id, contractor("Acme", "345678912"))
    with pytest.raises(RepositoryError, match="no contractor"):
        repo.update(999, contractor())
    repo.delete(globex.id)
    with pytest.raises(RepositoryError, match="no contractor"):
        repo.delete(globex.id)


def test_contractor_with_invoices_cannot_be_deleted(db_session: Session) -> None:
    contractors = ContractorRepository(db_session)
    record = contractors.add(contractor(), NOW)
    InvoiceRepository(db_session).add_draft(record.id, draft(), NOW)
    assert contractors.has_invoices(record.id)
    with pytest.raises(RepositoryError, match="invoices"):
        contractors.delete(record.id)


def test_draft_round_trips_exactly(db_session: Session) -> None:
    record = ContractorRepository(db_session).add(contractor(), NOW)
    stored = InvoiceRepository(db_session).add_draft(record.id, draft(), NOW)
    loaded = InvoiceRepository(db_session).get(stored.id)
    assert loaded is not None
    assert loaded.invoice == draft()
    assert loaded.invoice.lines[0].quantity == Decimal("7.5")
    assert loaded.invoice.lines[0].net == Money.of("900.00", Currency.PLN)
    assert loaded.invoice.totals == draft().totals
    assert loaded.issued_at is None
    assert InvoiceRepository(db_session).get(999) is None


def test_drafts_can_be_edited_issued_invoices_cannot(db_session: Session) -> None:
    contractors, invoices = ContractorRepository(db_session), InvoiceRepository(db_session)
    record = contractors.add(contractor(), NOW)
    stored = invoices.add_draft(record.id, draft(), NOW)

    edited = draft().with_lines((lines()[0],))
    assert len(invoices.update_draft(stored.id, edited).invoice.lines) == 1

    issued = edited.issue(number())
    done = invoices.mark_issued(stored.id, issued, NOW)
    assert done.invoice.status is InvoiceStatus.ISSUED
    assert str(done.invoice.number) == "1/10/2026"
    assert done.issued_at == NOW

    with pytest.raises(RepositoryError, match="immutable"):
        invoices.update_draft(stored.id, edited)
    with pytest.raises(RepositoryError, match="immutable"):
        invoices.mark_issued(stored.id, issued, NOW)
    with pytest.raises(RepositoryError, match="only drafts"):
        invoices.delete_draft(stored.id)


def test_repository_guards(db_session: Session) -> None:
    contractors, invoices = ContractorRepository(db_session), InvoiceRepository(db_session)
    record = contractors.add(contractor(), NOW)
    issued = draft().issue(number())
    with pytest.raises(RepositoryError, match="only drafts"):
        invoices.add_draft(record.id, issued, NOW)
    stored = invoices.add_draft(record.id, draft(), NOW)
    with pytest.raises(RepositoryError, match="use mark_issued"):
        invoices.update_draft(stored.id, issued)
    with pytest.raises(RepositoryError, match="must be issued"):
        invoices.mark_issued(stored.id, draft(), NOW)
    with pytest.raises(RepositoryError, match="no invoice"):
        invoices.update_draft(999, draft())
    with pytest.raises(RepositoryError, match="no invoice"):
        invoices.mark_issued(999, issued, NOW)
    with pytest.raises(RepositoryError, match="no invoice"):
        invoices.delete_draft(999)
    invoices.delete_draft(stored.id)
    assert invoices.get(stored.id) is None


def test_invoice_numbers_are_unique_in_the_database(db_session: Session) -> None:
    contractors, invoices = ContractorRepository(db_session), InvoiceRepository(db_session)
    record = contractors.add(contractor(), NOW)
    first = invoices.add_draft(record.id, draft(), NOW)
    second = invoices.add_draft(record.id, draft(), NOW)
    invoices.mark_issued(first.id, draft().issue(number()), NOW)
    with pytest.raises(IntegrityError):
        invoices.mark_issued(second.id, draft().issue(number()), NOW)
    db_session.rollback()


def test_snapshots_keep_issued_invoices_stable_when_a_contractor_changes(
    db_session: Session,
) -> None:
    contractors, invoices = ContractorRepository(db_session), InvoiceRepository(db_session)
    record = contractors.add(contractor(), NOW)
    stored = invoices.add_draft(record.id, draft(), NOW)
    invoices.mark_issued(stored.id, draft().issue(number()), NOW)
    contractors.update(record.id, contractor("Zupełnie Inna Nazwa"))
    loaded = invoices.get(stored.id)
    assert loaded is not None
    assert loaded.invoice.contractor.name == "Acme Sp. z o.o."
    assert loaded.invoice.seller == seller()


def test_list_filters_and_ordering(db_session: Session) -> None:
    contractors, invoices = ContractorRepository(db_session), InvoiceRepository(db_session)
    acme = contractors.add(contractor(), NOW)
    globex = contractors.add(contractor("Globex S.A.", "345678912"), NOW)
    october = invoices.add_draft(acme.id, draft(date(2026, 10, 30)), NOW)
    invoices.mark_issued(october.id, draft(date(2026, 10, 30)).issue(number()), NOW)
    invoices.add_draft(globex.id, draft(date(2026, 11, 30), globex.contractor), NOW)

    everything = invoices.search()
    assert [r.invoice.issue_date for r in everything] == [date(2026, 11, 30), date(2026, 10, 30)]
    assert len(invoices.search(InvoiceFilter(period=Period(2026, 10)))) == 1
    assert len(invoices.search(InvoiceFilter(contractor_id=globex.id))) == 1
    assert len(invoices.search(InvoiceFilter(status=InvoiceStatus.DRAFT))) == 1
    assert len(invoices.search(InvoiceFilter(status=InvoiceStatus.ISSUED))) == 1
    assert invoices.search(InvoiceFilter(period=Period(2027, 1))) == []
    assert invoices.issued_numbers() == [number()]


def test_latest_invoice_of_a_contractor_feeds_copy_last_month(db_session: Session) -> None:
    contractors, invoices = ContractorRepository(db_session), InvoiceRepository(db_session)
    record = contractors.add(contractor(), NOW)
    assert invoices.latest_for_contractor(record.id) is None
    invoices.add_draft(record.id, draft(date(2026, 9, 30)), NOW)
    newest = invoices.add_draft(record.id, draft(date(2026, 10, 30)), NOW)
    latest = invoices.latest_for_contractor(record.id)
    assert latest is not None
    assert latest.id == newest.id


def test_vat_method_and_ksef_number_are_persisted(db_session: Session) -> None:
    contractors, invoices = ContractorRepository(db_session), InvoiceRepository(db_session)
    record = contractors.add(contractor(), NOW)
    base = draft()
    per_rate = Invoice(
        base.contractor,
        base.issue_date,
        base.sale_date,
        14,
        base.lines,
        vat_method=VatMethod.PER_RATE_SUM,
        seller=seller(),
    )
    stored = invoices.add_draft(record.id, per_rate, NOW)
    issued = per_rate.issue(number()).with_ksef_number("KSEF-X")
    invoices.mark_issued(stored.id, issued, NOW)
    loaded = invoices.get(stored.id)
    assert loaded is not None
    assert loaded.invoice.vat_method is VatMethod.PER_RATE_SUM
    assert loaded.invoice.ksef_number == "KSEF-X"


def test_timestamps_come_back_utc_aware_after_a_fresh_read(db_session: Session) -> None:
    contractors, invoices = ContractorRepository(db_session), InvoiceRepository(db_session)
    record = contractors.add(contractor(), NOW)
    stored = invoices.add_draft(record.id, draft(), NOW)
    invoices.mark_issued(stored.id, draft().issue(number()), NOW)
    db_session.commit()
    db_session.expire_all()  # force a real read from SQLite instead of the identity map
    loaded = invoices.get(stored.id)
    assert loaded is not None
    assert loaded.created_at == NOW
    assert loaded.issued_at == NOW
    assert loaded.issued_at is not None
    assert loaded.issued_at.tzinfo is not None


def test_utc_datetime_normalizes_offsets_and_rejects_naive_values() -> None:
    column = UtcDateTime()
    plus_two = datetime(2026, 12, 1, 12, 0, tzinfo=timezone(timedelta(hours=2)))
    naive_utc = datetime.fromisoformat("2026-12-01T10:00:00")
    assert column.process_bind_param(plus_two, None) == naive_utc  # type: ignore[arg-type]
    assert column.process_bind_param(None, None) is None  # type: ignore[arg-type]
    assert column.process_result_value(None, None) is None  # type: ignore[arg-type]
    restored = column.process_result_value(naive_utc, None)  # type: ignore[arg-type]
    assert restored == NOW
    with pytest.raises(ValueError, match="timezone-aware"):
        column.process_bind_param(naive_utc, None)  # type: ignore[arg-type]
