"""Is a month really closed? The owner's checklist, answered from the data and the archive.

The app can see that a step was done and its document is there; it does not read the content of
imported receipts, so "closed" means complete, not audited.
"""

from __future__ import annotations

from dataclasses import dataclass

from myinvoices.db.repositories import SyncRepository
from myinvoices.domain.month import MonthStatus
from myinvoices.domain.period import Period
from myinvoices.localtime import to_local
from myinvoices.services.archive import (
    COSTS,
    DATABASE,
    JPK,
    JPK_PREFIX,
    SALES,
    ArchiveService,
    UploadKind,
)
from myinvoices.services.month import MonthOverview, MonthService


@dataclass(frozen=True, slots=True)
class ClosingStep:
    title: str
    missing: tuple[str, ...]  # what still has to be done; empty when the step is done
    link: str

    @property
    def done(self) -> bool:
        return not self.missing


@dataclass(frozen=True, slots=True)
class Closing:
    period: Period
    steps: tuple[ClosingStep, ...]

    @property
    def closed(self) -> bool:
        return all(step.done for step in self.steps)

    @property
    def open_steps(self) -> int:
        return sum(not step.done for step in self.steps)


class ClosingService:
    def __init__(self, months: MonthService, archive: ArchiveService) -> None:
        self.months = months
        self.archive = archive

    def check(self, period: Period) -> Closing:
        """Bring the archive up to date, then compare the month with the checklist."""
        self.archive.refresh(period)
        overview = self.months.overview(period)
        key = f"{period.year:04d}-{period.month:02d}"
        month, archive = f"/month?period={key}", f"/archive?period={key}"
        return Closing(
            period,
            (
                ClosingStep(
                    "Faktury sprzedaży mają numer KSeF i UPO", self._sales(overview), month
                ),
                ClosingStep(
                    "Koszty pobrane, miesiąc zaksięgowany bez zaległych zmian",
                    self._booking(overview),
                    month,
                ),
                ClosingStep("JPK_V7M ma UPO", self._jpk(overview), f"/jpk?period={key}"),
                ClosingStep("DRA przyjęta przez ZUS", self._dra(period), archive),
                ClosingStep(
                    "Płatności zrobione i oznaczone jako opłacone", self._payments(overview), month
                ),
                ClosingStep("Dokumenty i kopia bazy w archiwum", self._files(overview), archive),
            ),
        )

    def _sales(self, overview: MonthOverview) -> tuple[str, ...]:
        if not overview.invoices:
            return ("brak wystawionej faktury",)
        missing = ["są jeszcze szkice faktur"] if overview.drafts else []
        for record in overview.invoices:
            number = record.invoice.number
            if record.ksef.state == "imported":
                continue
            if record.ksef.state != "accepted":
                missing.append(f"faktura {number} nie ma numeru KSeF")
            elif self.archive.invoices.ksef_upo(record.id) is None:
                missing.append(f"faktura {number} nie ma UPO")
        return tuple(missing)

    def _booking(self, overview: MonthOverview) -> tuple[str, ...]:
        missing = []
        sync = SyncRepository(self.archive.session)
        last_success = sync.state().last_success_at
        if last_success is None or to_local(last_success).date() <= overview.period.last_day:
            missing.append("koszty nie były pobrane po zakończeniu miesiąca")
        last_run = sync.last_run()
        if last_run is not None and last_run.problems:
            missing.append("część faktur z KSeF nie dała się odczytać")
        if overview.status is MonthStatus.NEEDS_REBOOKING:
            missing.append("dane się zmieniły: zaksięguj ponownie")
        elif overview.status is not MonthStatus.BOOKED:
            missing.append("miesiąc nie jest zaksięgowany")
        return tuple(missing)

    def _jpk(self, overview: MonthOverview) -> tuple[str, ...]:
        receipt = self.archive.archive.latest_upload(overview.period, UploadKind.JPK_UPO)
        if receipt is None:
            return ("dodaj UPO pliku JPK_V7M do archiwum",)
        revision = overview.revision
        if revision and receipt < to_local(revision.booked_at).replace(tzinfo=None, microsecond=0):
            return ("po ostatnim księgowaniu wyślij korektę JPK i dodaj jej UPO",)
        return ()

    def _dra(self, period: Period) -> tuple[str, ...]:
        if self.archive.archive.latest_upload(period, UploadKind.DRA) is None:
            return ("dodaj potwierdzenie z ZUS do archiwum",)
        return ()

    def _payments(self, overview: MonthOverview) -> tuple[str, ...]:
        if not overview.obligations:
            return ("kwoty pojawią się po zaksięgowaniu",)
        names = {"zus": "ZUS", "income_tax": "ryczałt", "vat7": "VAT"}
        return tuple(
            f"{names[v.obligation.kind.value]} nie jest oznaczony jako opłacony"
            for v in overview.obligations
            if v.obligation.amount.amount > 0 and v.paid_at is None
        )

    def _files(self, overview: MonthOverview) -> tuple[str, ...]:
        files = self.archive.archive.files(overview.period)
        count = dict.fromkeys((SALES, COSTS, DATABASE), 0)
        for file in files:
            if file.folder in count and (file.folder != SALES or file.name.endswith(".pdf")):
                count[file.folder] += 1
        missing = []
        if not overview.invoices or count[SALES] < len(overview.invoices):
            missing.append("nie wszystkie faktury sprzedaży mają PDF w archiwum")
        if count[COSTS] < len(overview.costs):
            missing.append("brakuje faktur kosztowych")
        if not any(f.folder == JPK and f.name.startswith(f"{JPK_PREFIX}_") for f in files):
            missing.append("pobierz plik JPK_V7M (zapisze się w archiwum)")
        if not count[DATABASE]:
            missing.append("brak kopii bazy")
        return tuple(missing)
