import threading
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.orm import Session

from myinvoices.db.repositories import (
    CostRepository,
    InvoiceRepository,
    RepositoryError,
    SyncRepository,
    SyncRun,
    SyncState,
)
from myinvoices.db.session import make_engine, make_session_factory, run_migrations
from myinvoices.domain.cost_invoice import CostInvoice
from myinvoices.domain.money import Currency, Money
from myinvoices.domain.period import Period
from myinvoices.integrations.ksef.client import (
    FetchResult,
    KsefError,
    KsefRateLimitedError,
    ReceivedInvoice,
)
from myinvoices.integrations.ksef.fake import FakeKsefClient
from myinvoices.services.ksef_sync import CostSyncService, SyncCoordinator
from tests.unit.ksef_samples import ksef_number, purchase_invoice_xml

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


def pln(value: str) -> Money:
    return Money.of(value, Currency.PLN)


# ---- repositories ------------------------------------------------------------------------------


def test_cost_invoices_are_stored_once_and_read_back_exactly(db_session: Session) -> None:
    repo = CostRepository(db_session)
    xml = purchase_invoice_xml()
    cost = CostInvoice(
        ksef_number(day="20261205"), "Dostawca Demo", "FV/1", date(2026, 12, 4), pln("100.00"),
        pln("23.00"), acquired_on=date(2026, 12, 5), seller_nip="1234567890",
    )  # fmt: skip
    assert repo.add_if_new(cost, xml, T0) is True
    assert repo.add_if_new(cost, xml, T0) is False  # idempotent by KSeF number
    assert repo.count() == 1
    loaded = repo.get_by_ksef(cost.ksef_number)
    assert loaded is not None
    assert loaded.cost == cost
    assert loaded.xml == xml
    assert loaded.first_seen_at == T0
    assert loaded.included_in_revision is None
    assert repo.get_by_ksef("missing") is None


def test_costs_are_listed_newest_first_and_grouped_by_receipt_month(db_session: Session) -> None:
    repo = CostRepository(db_session)
    for day, issue in (("20261104", date(2026, 11, 3)), ("20261202", date(2026, 11, 30))):
        cost = CostInvoice(
            ksef_number(day=day), "S", f"N{day}", issue, pln("10"), pln("2.30"),
            acquired_on=date(int(day[:4]), int(day[4:6]), int(day[6:])),
        )  # fmt: skip
        repo.add_if_new(cost, b"<x/>", T0)
    assert [r.cost.acquired_on for r in repo.all()] == [date(2026, 12, 2), date(2026, 11, 4)]
    assert len(repo.all(only_open=True)) == 2
    # issued on 30 November but received on 2 December: it belongs to December
    assert [r.cost.number for r in repo.for_period(Period(2026, 12))] == ["N20261202"]
    assert [r.cost.number for r in repo.for_period(Period(2026, 11))] == ["N20261104"]


def test_sync_state_and_runs_round_trip(db_session: Session) -> None:
    repo = SyncRepository(db_session)
    assert repo.state() == SyncState()
    assert repo.last_run() is None
    state = SyncState(T0, T0, None)
    repo.save_state(state)
    repo.save_state(SyncState(T0 + timedelta(hours=1), T0, "boom"))
    assert repo.state().high_water_mark == T0 + timedelta(hours=1)
    assert repo.state().last_error == "boom"
    run = SyncRun(T0, T0 + timedelta(seconds=2), "ok", "start", 3, 2, ("problem",))
    repo.add_run(run)
    assert repo.last_run() == run
    assert repo.run_count() == 1


def test_ksef_submission_state_is_stored_for_issued_invoices_only(db_session: Session) -> None:
    from myinvoices.db.repositories import ContractorRepository
    from tests.integration.test_db import NOW, contractor, draft, number

    record = ContractorRepository(db_session).add(contractor(), NOW)
    invoices = InvoiceRepository(db_session)
    stored = invoices.add_draft(record.id, draft(), NOW)
    with pytest.raises(RepositoryError, match="issued"):
        invoices.set_ksef_state(stored.id, state="pending")
    invoices.mark_issued(stored.id, draft().issue(number()), NOW)
    updated = invoices.set_ksef_state(
        stored.id, state="pending", reference="REF-1", sent_at=NOW, xml=b"<xml/>"
    )
    assert updated.ksef.state == "pending"
    assert updated.ksef.reference == "REF-1"
    assert updated.ksef.has_xml
    assert invoices.ksef_xml(stored.id) == b"<xml/>"
    accepted = invoices.set_ksef_state(stored.id, state="accepted", ksef_number="NUM-1")
    assert accepted.invoice.ksef_number == "NUM-1"
    assert accepted.ksef.reference == "REF-1"  # earlier details are kept
    assert invoices.ksef_xml(999) is None
    with pytest.raises(RepositoryError, match="no invoice"):
        invoices.set_ksef_state(999, state="pending")


# ---- the sync service --------------------------------------------------------------------------


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def fake(clock: Clock) -> FakeKsefClient:
    return FakeKsefClient(lambda: T0 + timedelta(hours=1))


def service(db_session: Session, fake: FakeKsefClient, clock: Clock) -> CostSyncService:
    return CostSyncService(db_session, fake, clock)


def test_a_first_sync_imports_everything_and_records_the_run(
    db_session: Session, fake: FakeKsefClient, clock: Clock
) -> None:
    fake.deliver(purchase_invoice_xml(number="A"), T0 - timedelta(days=2))
    fake.deliver(purchase_invoice_xml(number="B", issue_date="2026-11-30"), T0 - timedelta(days=1))
    result = service(db_session, fake, clock).sync("start")
    assert (result.ok, result.fetched, result.new, result.problems) == (True, 2, 2, ())
    assert CostRepository(db_session).count() == 2
    run = SyncRepository(db_session).last_run()
    assert run is not None
    assert (run.status, run.trigger, run.new) == ("ok", "start", 2)
    state = SyncRepository(db_session).state()
    assert state.high_water_mark == T0 + timedelta(hours=1)
    assert state.last_error is None


def test_syncing_again_adds_only_what_is_new(
    db_session: Session, fake: FakeKsefClient, clock: Clock
) -> None:
    fake.deliver(purchase_invoice_xml(number="A"), T0 - timedelta(days=1))
    sync = service(db_session, fake, clock)
    assert sync.sync().new == 1
    assert sync.sync().new == 0  # nothing since the high water mark
    fake.deliver(purchase_invoice_xml(number="LATE"), T0 + timedelta(hours=2))
    assert sync.sync().new == 1
    assert CostRepository(db_session).count() == 2


def test_the_same_invoice_delivered_twice_is_never_duplicated(
    db_session: Session, fake: FakeKsefClient, clock: Clock
) -> None:
    number = fake.deliver(purchase_invoice_xml(number="A"), T0 - timedelta(days=1))
    sync = service(db_session, fake, clock)
    sync.sync()
    SyncRepository(db_session).save_state(SyncState(None, None, None))  # forget the mark
    result = sync.sync()
    assert (result.fetched, result.new) == (1, 0)
    assert CostRepository(db_session).count() == 1
    stored = CostRepository(db_session).get_by_ksef(number)
    assert stored is not None
    assert stored.cost.period == Period.of(T0.date() - timedelta(days=1))


def test_a_broken_invoice_is_reported_but_does_not_block_the_others(
    db_session: Session, fake: FakeKsefClient, clock: Clock
) -> None:
    fake.deliver(purchase_invoice_xml(number="GOOD"), T0 - timedelta(days=2))
    bad = fake.deliver(purchase_invoice_xml(number="BAD"), T0 - timedelta(days=1))
    # corrupt the stored document of the second invoice after delivery
    fake._inbox[1] = ReceivedInvoice(bad, T0 - timedelta(days=1), b"<not-an-invoice/>")
    result = service(db_session, fake, clock).sync()
    assert (result.ok, result.new) == (True, 1)
    assert len(result.problems) == 1
    assert bad in result.problems[0]
    # the mark stays before the failing invoice so it is retried next time
    mark = SyncRepository(db_session).state().high_water_mark
    assert mark is not None
    assert mark < T0 - timedelta(days=1)
    assert service(db_session, fake, clock).sync().problems  # still reported until it can be read


def test_an_unsupported_invoice_does_not_stop_the_sync(
    db_session: Session, fake: FakeKsefClient, clock: Clock
) -> None:
    fake.deliver(purchase_invoice_xml(number="EUR", currency="EUR"), T0 - timedelta(days=1))
    result = service(db_session, fake, clock).sync()
    assert result.ok
    assert "unsupported currency" in result.problems[0]


def test_an_outage_is_recorded_not_raised_and_the_mark_is_kept(
    db_session: Session, fake: FakeKsefClient, clock: Clock
) -> None:
    sync = service(db_session, fake, clock)
    fake.deliver(purchase_invoice_xml(number="A"), T0 - timedelta(days=1))
    sync.sync()
    mark = SyncRepository(db_session).state().high_water_mark
    fake.unavailable = True
    result = sync.sync()
    assert not result.ok
    assert "niedostępny" in result.problems[0]
    state = SyncRepository(db_session).state()
    assert state.high_water_mark == mark
    assert state.last_error is not None
    assert state.last_success_at is not None
    last = SyncRepository(db_session).last_run()
    assert last is not None
    assert last.status == "error"


def test_a_rate_limit_asks_the_user_to_wait(db_session: Session, clock: Clock) -> None:
    class Limited:
        environment = "fake"

        def fetch_purchase_invoices(self, since: datetime | None) -> FetchResult:
            raise KsefRateLimitedError(30)

        def submit_invoice(self, xml: bytes) -> str:
            raise KsefError("unused")

        def get_submission_status(self, reference: str) -> object:
            raise KsefError("unused")

    result = CostSyncService(db_session, Limited(), clock).sync()  # type: ignore[arg-type]
    assert not result.ok
    assert "30 s" in result.problems[0]


# ---- the coordinator ---------------------------------------------------------------------------


def test_the_coordinator_runs_one_sync_at_a_time(tmp_path: object, clock: Clock) -> None:
    engine = make_engine(tmp_path / "c.sqlite3")  # type: ignore[operator]
    run_migrations(engine)
    factory = make_session_factory(engine)
    release = threading.Event()
    started = threading.Event()

    class Slow(FakeKsefClient):
        def fetch_purchase_invoices(self, since: datetime | None) -> FetchResult:
            started.set()
            release.wait(5)
            return super().fetch_purchase_invoices(since)

    coordinator = SyncCoordinator(factory, Slow(lambda: T0), clock)
    first: list[object] = []
    thread = threading.Thread(target=lambda: first.append(coordinator.run("start")))
    thread.start()
    assert started.wait(5)
    assert coordinator.running
    assert coordinator.run("manual") is None  # refused while the first one runs
    release.set()
    thread.join(5)
    assert not coordinator.running
    assert coordinator.last_result is not None
    assert coordinator.last_result.ok
    assert coordinator.run("manual") is not None  # free again
    engine.dispose()
