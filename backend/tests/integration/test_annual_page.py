"""The annual settlement page: ledger export and the paid contributions the owner enters."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from myinvoices.db.tax_repositories import ZusRepository
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.domain.tax import ZusEntry
from myinvoices.services.annual import AnnualService


def pln(value: str) -> Money:
    return Money.of(value, Currency.PLN)


def test_aprils_settlement_of_the_previous_year_is_not_this_years_contribution(
    db_session: Session,
) -> None:
    zus = ZusRepository(db_session)
    for month, health in ((1, "800.00"), (4, "1300.00"), (5, "800.00")):
        zus.save(ZusEntry(Period(2026, month), pln("0"), pln(health), pln("0")))
    view = AnnualService(db_session, lambda: datetime(2026, 12, 7, tzinfo=UTC)).year(2026)
    assert view.settlement.health is not None
    assert view.settlement.health.already_due == pln("9600.00")


def test_the_page_stores_the_contributions_paid_and_exports_the_ledger(
    client: TestClient,
) -> None:
    page = client.get("/reports/annual/2026")
    assert page.status_code == 200
    assert "PIT-28" in page.text

    saved = client.post("/reports/annual/2026", data={"social": "1 234,50", "health": "600"})
    assert saved.status_code == 200
    assert "1234.50" in saved.text

    refused = client.post("/reports/annual/2026", data={"social": "x", "health": "1"})
    assert refused.status_code == 400

    ledger = client.get("/reports/annual/2026/ledger.csv")
    assert ledger.status_code == 200
    assert "Numer KSeF" in ledger.text
