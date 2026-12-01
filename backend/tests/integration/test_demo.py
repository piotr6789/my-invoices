from datetime import UTC, datetime
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from myinvoices.config import Settings
from myinvoices.domain.money import Currency, Money
from myinvoices.main import create_app
from myinvoices.services.demo import seed_demo
from myinvoices.services.invoicing import InvoicingService


def clock() -> datetime:
    return datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def test_seed_fills_an_empty_database_once(db_session: Session) -> None:
    assert seed_demo(db_session, clock) is True
    assert seed_demo(db_session, clock) is False  # never touches existing data
    invoices = InvoicingService(db_session, clock).search()
    assert len(invoices) == 14  # 11 months for the first buyer + 3 quarterly ones
    assert all(r.invoice.is_issued for r in invoices)


def test_seeded_invoices_are_numbered_per_month_and_arithmetically_exact(
    db_session: Session,
) -> None:
    seed_demo(db_session, clock)
    records = InvoicingService(db_session, clock).search()
    numbers = sorted(str(r.invoice.number) for r in records)
    assert "1/03/2026" in numbers
    assert "2/03/2026" in numbers  # two invoices in March
    january = next(r for r in records if str(r.invoice.number) == "1/01/2026")
    # 165 hours x 130 + on-call 3 500 (odd months)
    assert january.invoice.totals.net == Money.of("24950.00", Currency.PLN)
    assert january.invoice.totals.gross == january.invoice.totals.net + january.invoice.totals.vat


def test_demo_mode_uses_its_own_database_and_shows_a_banner(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, demo_mode=True, env="dev", demo_latency_ms=0)
    with TestClient(create_app(settings)) as client:
        assert "TRYB DEMO" in client.get("/").text
        listing = client.get("/invoices").text
        assert "1/11/2026" in listing
        assert "Acme Sp. z o.o." in listing
        assert client.get("/invoices/1/pdf").status_code == 200
    assert (tmp_path / "myinvoices-demo.sqlite3").is_file()
    assert not (tmp_path / "myinvoices.sqlite3").exists()


def test_demo_mode_is_ignored_in_production(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, demo_mode=True, env="prod", demo_latency_ms=0)
    assert settings.demo_active is False
    with TestClient(create_app(settings)) as client:
        assert "TRYB DEMO" not in client.get("/").text
        assert "Brak faktur" in client.get("/invoices").text
    assert (tmp_path / "myinvoices.sqlite3").is_file()
    assert not (tmp_path / "myinvoices-demo.sqlite3").exists()
