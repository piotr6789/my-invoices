from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from myinvoices.db.models import CostInvoiceRow
from myinvoices.db.repositories import CostRepository
from myinvoices.db.tax_repositories import (
    DeductionRuleRepository,
    PayeeAccountRepository,
    TaxSettingsRepository,
    ZusRepository,
)
from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.month import MonthStatus
from myinvoices.domain.period import Period
from myinvoices.domain.tax import ObligationKind, ZusEntry
from myinvoices.integrations.ksef.fake import FakeKsefClient
from myinvoices.services.cost_deduction import CostDeductionService
from myinvoices.services.errors import ServiceError
from myinvoices.services.invoicing import InvoiceInput, InvoicingService, LineInput
from myinvoices.services.jpk import JpkService
from myinvoices.services.ksef_send import KsefSendService
from myinvoices.services.month import MonthService
from myinvoices.services.settings import SettingsService
from tests.integration.test_services import SELLER, valid_nip

OCT = Period(2026, 10)
NOV = Period(2026, 11)
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def clock() -> datetime:
    return NOW


def pln(value: str) -> Money:
    return Money.of(value, Currency.PLN)


@pytest.fixture
def world(db_session: Session) -> dict[str, int]:
    settings = SettingsService(db_session, clock)
    settings.save_seller(**SELLER)
    acme = settings.add_contractor("Acme Sp. z o.o.", valid_nip("234567891"), "ul. 1").id
    globex = settings.add_contractor("Globex S.A.", valid_nip("345678912"), "ul. 2").id
    return {"acme": acme, "globex": globex}


def issue(db_session: Session, contractor: int, day: date, lines: list[LineInput]) -> None:
    invoicing = InvoicingService(db_session, clock)
    record = invoicing.create_draft(InvoiceInput(contractor, day, day, 14, tuple(lines)))
    invoicing.issue(record.id)


def line(name: str, qty: str, price: str) -> LineInput:
    return LineInput(name, Decimal(qty), "godz.", Decimal(price), "23%")


def october(db_session: Session, world: dict[str, int]) -> None:
    """Two synthetic invoices: net 18 000,00 and 1 650,00, together 19 650,00 net."""
    issue(
        db_session,
        world["acme"],
        date(2026, 10, 30),
        [line("Rozwój", "100", "150"), line("Dyżury", "1", "3000")],
    )
    issue(
        db_session,
        world["globex"],
        date(2026, 10, 30),
        [line("A", "10", "110"), line("B", "5", "110")],
    )


def cost(
    ksef: str, day: date, vat: str, seller_nip: str = "1111111111", net: str = "100"
) -> CostInvoice:
    return CostInvoice(
        ksef,
        "Dostawca Demo",
        f"FV/{ksef}",
        day,
        pln(net),
        pln(vat),
        acquired_on=day,
        seller_nip=seller_nip,
    )


def add_cost(db_session: Session, **kwargs: str) -> None:
    ksef = kwargs.pop("ksef")
    day = date.fromisoformat(kwargs.pop("day"))
    CostRepository(db_session).add_if_new(cost(ksef, day, **kwargs), b"<x/>", NOW)


def configure_october_zus(db_session: Session) -> None:
    ZusRepository(db_session).save(ZusEntry(OCT, pln("400.10"), pln("800.20"), pln("0")))


# ---- the ritual --------------------------------------------------------------------------------


def test_booking_computes_the_three_obligations_like_infakt_would(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    ZusRepository(db_session).save(ZusEntry(OCT, pln("400.10"), pln("800.20"), pln("0")))
    add_cost(db_session, ksef="K1", day="2026-10-10", vat="300.00")
    service = MonthService(db_session, clock)
    assert service.overview(OCT).status is MonthStatus.OPEN
    service.complete(OCT)
    result = service.book(OCT)
    assert result.created
    amounts = {o.kind: o.amount for o in result.revision.obligations}
    assert amounts[ObligationKind.INCOME_TAX] == pln("2358")  # 12% of 19 650,00 = 2 358,00
    assert amounts[ObligationKind.ZUS] == pln("1200.30")
    # VAT out 4 519,50 (sum of line VATs) minus 300,00 = 4 219,50, rounded
    assert amounts[ObligationKind.VAT7] == pln("4220")
    zus = next(o for o in result.revision.obligations if o.kind is ObligationKind.ZUS)
    assert [p.label for p in zus.parts] == [
        "Składki społeczne",
        "Składki zdrowotne",
        "Fundusz pracy",
    ]


def test_month_flow_open_complete_booked_stale_rebooked(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    configure_october_zus(db_session)
    add_cost(db_session, ksef="K1", day="2026-10-10", vat="100")
    service = MonthService(db_session, clock)

    with pytest.raises(ServiceError, match="kompletny"):
        service.book(OCT)  # locked until the month is complete
    service.complete(OCT)
    assert service.overview(OCT).status is MonthStatus.COMPLETE
    first = service.book(OCT)
    assert first.revision.number == 1
    assert service.overview(OCT).status is MonthStatus.BOOKED
    assert service.book(OCT).created is False  # idempotent
    record = CostRepository(db_session).get_by_ksef("K1")
    assert record is not None
    assert record.included_in_revision == 1

    add_cost(db_session, ksef="K2", day="2026-10-28", vat="92")  # arrives after booking
    overview = service.overview(OCT)
    assert overview.status is MonthStatus.NEEDS_REBOOKING
    assert service.stale(OCT)
    vat_change = next(c for c in overview.changes if c.kind is ObligationKind.VAT7)
    assert vat_change.delta == pln("-92")
    assert [c.record.cost.ksef_number for c in overview.costs if c.late] == ["K2"]

    second = service.book(OCT)
    assert second.revision.number == 2
    assert second.new_cost_ids == ("K2",)
    after = service.overview(OCT)
    assert after.status is MonthStatus.BOOKED
    assert after.previous is not None
    assert after.previous.number == 1
    k2 = CostRepository(db_session).get_by_ksef("K2")
    assert k2 is not None
    assert k2.included_in_revision == 2


def test_completing_needs_issued_invoices_and_no_drafts(
    db_session: Session, world: dict[str, int]
) -> None:
    service = MonthService(db_session, clock)
    with pytest.raises(ServiceError, match="nie ma jeszcze wystawionych"):
        service.complete(OCT)
    InvoicingService(db_session, clock).create_draft(
        InvoiceInput(
            world["acme"], date(2026, 10, 30), date(2026, 10, 30), 14, (line("X", "1", "1"),)
        )
    )
    with pytest.raises(ServiceError, match="nie ma jeszcze wystawionych"):
        service.complete(OCT)
    october(db_session, world)
    with pytest.raises(ServiceError, match="szkice"):
        service.complete(OCT)


def test_a_completed_month_can_be_reopened_until_it_is_booked(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    service = MonthService(db_session, clock)
    service.complete(OCT)
    service.reopen(OCT)
    assert service.overview(OCT).status is MonthStatus.OPEN
    service.complete(OCT)
    service.book(OCT)
    with pytest.raises(ServiceError, match="Zaksięgowanego"):
        service.reopen(OCT)


def test_vat_deduction_can_be_set_per_invoice_per_seller_and_by_default(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    add_cost(db_session, ksef="K1", day="2026-10-10", vat="100", seller_nip="2222222222")
    add_cost(db_session, ksef="K2", day="2026-10-11", vat="100", seller_nip="3333333333")
    add_cost(db_session, ksef="K3", day="2026-10-12", vat="100", seller_nip="4444444444")
    DeductionRuleRepository(db_session).set("3333333333", Decimal(50), "paliwo")
    service = MonthService(db_session, clock)
    service.set_cost_deduction("K3", Decimal(0))
    lines = {c.record.cost.ksef_number: c for c in service.overview(OCT).costs}
    assert (lines["K1"].effective_percent, lines["K1"].source) == (Decimal(100), "default")
    assert (lines["K2"].effective_percent, lines["K2"].source) == (Decimal(50), "seller")
    assert (lines["K3"].effective_percent, lines["K3"].source) == (Decimal(0), "invoice")
    service.complete(OCT)
    vat7 = next(o for o in service.book(OCT).revision.obligations if o.kind is ObligationKind.VAT7)
    assert vat7.amount == pln("4370")  # 4 520 (rounded 4 519,50) - 150


def test_a_calibrated_month_with_the_real_rule_set_matches_the_expected_vat7(
    db_session: Session, world: dict[str, int]
) -> None:
    """Synthetic look-alike of a month reconciled with the inFakt purchase register.

    Seller rules: leasing 50%, fuel 50%, internet/telephone 100%, sports card 0%, others 100%.
    Half of an odd-grosz VAT rounds half-up (326,11 / 2 = 163,055 -> 163,06).
    """
    october(db_session, world)
    for seller, percent in (("5000000001", 50), ("5000000002", 50), ("5000000005", 0)):
        DeductionRuleRepository(db_session).set(seller, Decimal(percent), "")
    add_cost(db_session, ksef="L1", day="2026-10-04", vat="326.11", seller_nip="5000000001")
    add_cost(db_session, ksef="I1", day="2026-10-06", vat="16.00", seller_nip="5000000003")
    add_cost(db_session, ksef="T1", day="2026-10-21", vat="24.00", seller_nip="5000000004")
    add_cost(db_session, ksef="S1", day="2026-10-08", vat="25.00", seller_nip="5000000005")
    add_cost(db_session, ksef="B1", day="2026-10-15", vat="60.00", seller_nip="5000000006")
    service = MonthService(db_session, clock)
    service.complete(OCT)
    vat7 = next(o for o in service.book(OCT).revision.obligations if o.kind is ObligationKind.VAT7)
    # 4 519,50 -> 4 520; 163,06 + 16 + 24 + 0 + 60 = 263,06 -> 263; 4 520 - 263 = 4 257
    assert vat7.amount == pln("4257")


def test_changing_a_deduction_after_booking_asks_for_a_new_revision(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    add_cost(db_session, ksef="K1", day="2026-10-10", vat="100")
    service = MonthService(db_session, clock)
    service.complete(OCT)
    service.book(OCT)
    service.set_cost_deduction("K1", Decimal(50))
    assert service.overview(OCT).status is MonthStatus.NEEDS_REBOOKING
    assert service.book(OCT).revision.number == 2
    with pytest.raises(ServiceError, match="0 a 100"):
        service.set_cost_deduction("K1", Decimal(150))
    with pytest.raises(ServiceError, match="Nie znaleziono"):
        service.set_cost_deduction("NOPE", Decimal(10))
    service.set_cost_deduction("K1", None)  # back to the seller/default rule


def test_settings_feed_the_rules_zus_schedule_and_accounts(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    TaxSettingsRepository(db_session).save(Decimal(8), Decimal(100))
    ZusRepository(db_session).save(ZusEntry(OCT, pln("100"), pln("200"), pln("0")))
    ZusRepository(db_session).save(ZusEntry(NOV, pln("500"), pln("600"), pln("10")))
    PayeeAccountRepository(db_session).set(ObligationKind.ZUS, "ACCOUNT-ZUS")
    service = MonthService(db_session, clock)
    assert service.rules().income_tax_rate == Decimal(8)
    service.complete(OCT)
    obligations = service.book(OCT).revision.obligations
    by_kind = {o.kind: o for o in obligations}
    assert by_kind[ObligationKind.ZUS].amount == pln("300")  # the October entry, not November's
    assert by_kind[ObligationKind.INCOME_TAX].amount == pln("1572")  # 8% of 19 650,00 = 1 572,00
    shown = {v.obligation.kind: v for v in service.overview(OCT).obligations}
    assert shown[ObligationKind.ZUS].payee_account == "ACCOUNT-ZUS"
    assert shown[ObligationKind.VAT7].payee_account is None


def test_payments_can_be_marked_and_unmarked_only_after_booking(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    service = MonthService(db_session, clock)
    with pytest.raises(ServiceError, match="zaksięguj"):
        service.mark_paid(OCT, ObligationKind.ZUS, True)
    service.complete(OCT)
    service.book(OCT)
    service.mark_paid(OCT, ObligationKind.ZUS, True)
    zus = next(
        v for v in service.overview(OCT).obligations if v.obligation.kind is ObligationKind.ZUS
    )
    assert zus.paid_at == NOW
    service.mark_paid(OCT, ObligationKind.ZUS, False)
    zus = next(
        v for v in service.overview(OCT).obligations if v.obligation.kind is ObligationKind.ZUS
    )
    assert zus.paid_at is None


def test_costs_belong_to_the_month_of_receipt_and_periods_are_listed(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    add_cost(db_session, ksef="K1", day="2026-11-04", vat="23")  # received in November
    service = MonthService(db_session, clock)
    assert service.overview(OCT).costs == []
    assert len(service.overview(NOV).costs) == 1
    assert service.periods() == [NOV, OCT]


def test_the_preview_shows_what_booking_would_compute(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    service = MonthService(db_session, clock)
    overview = service.overview(OCT)
    assert overview.preview
    assert overview.obligations == []
    assert service.overview(NOV).preview == []


def test_a_seller_rule_can_leave_named_lines_out_of_the_deduction(
    db_session: Session, world: dict[str, int]
) -> None:
    october(db_session, world)
    xml = (
        b'<Faktura xmlns="urn:test"><Fa>'
        b"<FaWiersz><P_7>Telecom services</P_7><P_11>95.00</P_11><P_12>23</P_12></FaWiersz>"
        b"<FaWiersz><P_7>Non-telecom fee</P_7><P_11>5.00</P_11><P_12>23</P_12></FaWiersz>"
        b"</Fa></Faktura>"
    )
    add_cost(db_session, ksef="T1", day="2026-10-21", vat="23.00", seller_nip="5000000004")
    row = db_session.scalars(select(CostInvoiceRow)).one()
    row.xml = xml
    DeductionRuleRepository(db_session).set("5000000004", Decimal(100), "", "non-telecom")
    service = MonthService(db_session, clock)
    line = service.overview(OCT).costs[0]
    assert line.cost.deductible_vat == pln("21.85")
    assert CostDeductionService(db_session).effective(line.record) == line.effective_percent
    service.set_cost_deduction("T1", Decimal(100))  # the invoice's own setting wins
    assert service.overview(OCT).costs[0].cost.deductible_vat == pln("23.00")


def test_an_invoice_belongs_to_the_month_of_the_sale_not_of_the_paper(
    db_session: Session, world: dict[str, int]
) -> None:
    service = InvoicingService(db_session, clock)
    data = InvoiceInput(
        world["acme"], date(2027, 1, 2), date(2026, 12, 31), 14, (line("Work", "10", "100.00"),)
    )
    issued = service.issue(service.create_draft(data).id).invoice
    assert str(issued.number).endswith("/01/2027")  # numbered by the issue date
    assert issued.period == Period(2026, 12)
    months = MonthService(db_session, clock)
    assert len(months.overview(Period(2026, 12)).invoices) == 1
    assert months.overview(Period(2027, 1)).invoices == []
    assert service.months_with_invoices() == [Period(2027, 1)]


def test_a_vat_surplus_moves_to_the_next_month(db_session: Session, world: dict[str, int]) -> None:
    october, november = Period(2026, 10), Period(2026, 11)
    issue(db_session, world["acme"], date(2026, 10, 31), [line("Work", "10", "100.00")])  # VAT 230
    issue(db_session, world["acme"], date(2026, 11, 30), [line("Work", "10", "100.00")])
    months = MonthService(db_session, clock)
    cost = CostInvoice(
        "BIG",
        "Seller",
        "1",
        date(2026, 10, 5),
        Money(Decimal("2000.00"), Currency.PLN),
        Money(Decimal("460.00"), Currency.PLN),
        acquired_on=date(2026, 10, 5),
    )
    CostRepository(db_session).add_if_new(cost, b"<x/>", clock())
    for period in (october, november):
        months.complete(period)
    months.book(november)  # booked before October: nothing to carry yet
    first = months.book(october).revision
    assert first.obligation(ObligationKind.VAT7).amount.amount == Decimal("-230")
    assert months.overview(november).status is MonthStatus.NEEDS_REBOOKING
    second = months.book(november).revision.obligation(ObligationKind.VAT7)
    assert second.amount.amount == Decimal("0")
    assert [p.amount.amount for p in second.parts] == [Decimal("230")]
    sender = KsefSendService(db_session, FakeKsefClient(clock), clock)
    for record in months.overview(november).invoices:
        sender.send(record.id)  # the VAT file wants KSeF numbers
    summary = JpkService(db_session, clock).vat_summary(november)
    assert summary.fields[39] == 230
    assert summary.fields[48] == 230
    assert summary.to_pay == 0
    jpk = JpkService(db_session, clock)
    from tests.integration.test_jpk import PROFILE  # it imports from this module

    jpk.save_profile(PROFILE)
    assert b"P_39>230<" in jpk.v7m(november).content  # building validates against the XSD


def test_a_backdated_invoice_stays_in_its_month_whatever_the_sale_date_says(
    db_session: Session, world: dict[str, int]
) -> None:
    """Written on 2 December, dated 30 November, with the sale date left at today."""
    service = InvoicingService(db_session, clock)
    data = InvoiceInput(
        world["acme"], date(2026, 11, 30), date(2026, 12, 2), 14, (line("Work", "10", "100.00"),)
    )
    issued = service.issue(service.create_draft(data).id).invoice
    assert issued.period == Period(2026, 11)
    months = MonthService(db_session, clock)
    assert len(months.overview(Period(2026, 11)).invoices) == 1
    assert months.overview(Period(2026, 12)).invoices == []
