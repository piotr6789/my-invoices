"""The document archive: one folder per year and month, readable without the app.

``<root>/<year>/<month>/`` holds what the app can produce itself (sales invoices with their KSeF
XML and receipts, cost invoices, the JPK file as downloaded, a copy of the database) and what the
owner imports from elsewhere (the JPK receipt, the ZUS confirmation, bank confirmations).

Refreshing only adds what is missing, so it can run as often as needed. Invoices are archived once
they can no longer change (accepted by KSeF or imported from the previous system).
"""

from __future__ import annotations

import contextlib
import io
import re
import stat
import unicodedata
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from threading import Lock

from sqlalchemy.orm import Session

from myinvoices.db.repositories import CostRepository, InvoiceRecord, InvoiceRepository
from myinvoices.domain.period import Period
from myinvoices.integrations.ksef.client import KsefClient
from myinvoices.localtime import to_local
from myinvoices.services.backup import BackupError, create_backup
from myinvoices.services.errors import ServiceError
from myinvoices.services.invoice_documents import invoice_pdf
from myinvoices.services.ksef_send import KsefSendService

SALES = "sprzedaz"
COSTS = "koszty"
JPK = "jpk"
ZUS = "zus"
PAYMENTS = "przelewy"
OTHER = "inne"
DATABASE = "kopia-bazy"
FOLDERS = {
    SALES: "Faktury sprzedaży",
    COSTS: "Faktury kosztowe",
    JPK: "JPK_V7M i UPO",
    ZUS: "ZUS DRA",
    PAYMENTS: "Potwierdzenia przelewów",
    OTHER: "Inne dokumenty",
    DATABASE: "Kopia bazy danych",
}

STAMP = "%Y%m%d-%H%M%S"
JPK_PREFIX = "JPK_V7M"
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
ALLOWED_SUFFIXES = (".pdf", ".xml", ".xades", ".p7s", ".zip", ".png", ".jpg", ".jpeg", ".txt")

# The hourly schedule and an open page may refresh at the same moment and write the same files.
_REFRESH_LOCK = Lock()


class UploadKind(StrEnum):
    """What the owner may import; each kind has its folder and file name prefix."""

    JPK_UPO = "jpk_upo"
    DRA = "dra"
    PAYMENT = "payment"
    OTHER = "other"

    @property
    def folder(self) -> str:
        return _UPLOADS[self][0]

    @property
    def prefix(self) -> str:
        return _UPLOADS[self][1]

    @property
    def label(self) -> str:
        return _UPLOADS[self][2]


_UPLOADS = {
    UploadKind.JPK_UPO: (JPK, "UPO-JPK", "UPO pliku JPK_V7M"),
    UploadKind.DRA: (ZUS, "DRA", "Potwierdzenie ZUS DRA"),
    UploadKind.PAYMENT: (PAYMENTS, "przelew", "Potwierdzenie przelewu"),
    UploadKind.OTHER: (OTHER, "dokument", "Inny dokument"),
}


@dataclass(frozen=True, slots=True)
class ArchivedFile:
    folder: str
    name: str
    size_bytes: int

    @property
    def path(self) -> str:
        return f"{self.folder}/{self.name}"

    @property
    def imported(self) -> bool:
        """Brought in by the owner, so the owner may remove it again."""
        return any(self.name.startswith(f"{kind.prefix}_") for kind in UploadKind)


class Archive:
    """The folders and files on disk; knows nothing about the database."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def month_dir(self, period: Period) -> Path:
        return self.root / f"{period.year:04d}" / f"{period.month:02d}"

    def prepare(self, period: Period) -> Path:
        month = self.month_dir(period)
        for folder in FOLDERS:
            (month / folder).mkdir(parents=True, exist_ok=True)
        return month

    def files(self, period: Period) -> list[ArchivedFile]:
        month = self.month_dir(period)
        found: list[ArchivedFile] = []
        for folder in FOLDERS:
            if not (month / folder).is_dir():
                continue
            for path in sorted((month / folder).iterdir()):
                if path.name.endswith(".partial"):
                    continue
                try:
                    status = path.stat()
                except FileNotFoundError:  # a background refresh just replaced the database copy
                    continue
                if stat.S_ISREG(status.st_mode):
                    found.append(ArchivedFile(folder, path.name, status.st_size))
        return found

    def add_missing(self, period: Period, folder: str, name: str, content: bytes) -> bool:
        target = self.prepare(period) / folder / name
        if target.exists():
            return False
        _write(target, content)
        return True

    def add_upload(
        self, period: Period, kind: UploadKind, filename: str, content: bytes, now: datetime
    ) -> str:
        suffix = Path(filename).suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            raise ServiceError("Dozwolone pliki: " + ", ".join(ALLOWED_SUFFIXES))
        if not content:
            raise ServiceError("Wybrany plik jest pusty")
        if len(content) > MAX_UPLOAD_BYTES:
            raise ServiceError("Plik jest za duży (limit 10 MB)")
        name = f"{kind.prefix}_{to_local(now):{STAMP}}_{_safe_stem(filename)}{suffix}"
        _write(self.prepare(period) / kind.folder / name, content)
        return name

    def keep_jpk(self, period: Period, filename: str, content: bytes, now: datetime) -> None:
        """Keep the JPK file as downloaded. A copy that was never filed (no receipt imported
        after it) is replaced, so each filing leaves exactly one file."""
        folder = self.prepare(period) / JPK
        receipt = self.latest_upload(period, UploadKind.JPK_UPO)
        for path in folder.glob(f"{JPK_PREFIX}_*"):
            saved = _stamp(path.name)
            if receipt is None or (saved is not None and saved > receipt):
                path.unlink()
        _write(folder / f"{JPK_PREFIX}_{to_local(now):{STAMP}}_{_safe_stem(filename)}.xml", content)

    def latest_upload(self, period: Period, kind: UploadKind) -> datetime | None:
        """When the newest file of this kind was imported (local wall-clock time)."""
        folder = self.month_dir(period) / kind.folder
        stamps = [s for p in folder.glob(f"{kind.prefix}_*") if (s := _stamp(p.name))]
        return max(stamps, default=None)

    def find(self, period: Period, relative: str) -> Path | None:
        """The file named ``folder/name``; only files that are listed can be reached."""
        if any(f.path == relative for f in self.files(period)):
            return self.month_dir(period) / relative
        return None

    def remove_upload(self, period: Period, relative: str) -> None:
        for file in self.files(period):
            if file.path == relative and file.imported:
                (self.month_dir(period) / relative).unlink()
                return
        raise ServiceError("Usunąć można tylko zaimportowany plik")

    def zip(self, period: Period) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as bundle:
            for file in self.files(period):
                with contextlib.suppress(FileNotFoundError):  # replaced meanwhile
                    bundle.write(self.month_dir(period) / file.path, file.path)
        return buffer.getvalue()


class ArchiveService:
    """Puts what the app knows about a month into its archive folder."""

    def __init__(
        self,
        session: Session,
        archive: Archive,
        db_path: Path,
        clock: Callable[[], datetime],
        ksef: KsefClient | None,
        ksef_env: str,
    ) -> None:
        self.session = session
        self.archive = archive
        self.db_path = db_path
        self.clock = clock
        self.ksef = ksef
        self.ksef_env = ksef_env
        self.invoices = InvoiceRepository(session)
        self.costs = CostRepository(session)

    def refresh(self, period: Period) -> list[str]:
        """Add everything missing; returns what could not be archived, in the owner's words."""
        with _REFRESH_LOCK:
            return self._refresh(period)

    def _refresh(self, period: Period) -> list[str]:
        self.archive.prepare(period)
        problems: list[str] = []
        for record in self.invoices.accounted_in(period):
            if record.invoice.is_issued and record.ksef.state in ("accepted", "imported"):
                problems += self._sales(period, record)
        for cost in self.costs.for_period(period):
            number = cost.cost.ksef_number
            xml = self.costs.xml(number)
            if xml:
                self.archive.add_missing(period, COSTS, f"{_safe_stem(number)}.xml", xml)
        try:
            create_backup(
                self.db_path, self.archive.month_dir(period) / DATABASE, self.clock(), keep=1
            )
        except BackupError:
            problems.append("Nie udało się zapisać kopii bazy danych")
        return problems

    def _sales(self, period: Period, record: InvoiceRecord) -> list[str]:
        name = str(record.invoice.number).replace("/", "-")
        existing = {f.name for f in self.archive.files(period) if f.folder == SALES}
        if f"Faktura-{name}.pdf" not in existing:
            pdf = invoice_pdf(self.session, record, self.ksef_env)
            self.archive.add_missing(period, SALES, f"Faktura-{name}.pdf", pdf)
        xml = self.invoices.ksef_xml(record.id)
        if xml:
            self.archive.add_missing(period, SALES, f"Faktura-{name}.xml", xml)
        if record.ksef.state != "accepted" or f"UPO-{name}.xml" in existing:
            return []
        upo = self.invoices.ksef_upo(record.id)
        if upo is None and self.ksef is not None:
            try:
                upo = KsefSendService(self.session, self.ksef, self.clock).upo(record.id)
            except ServiceError as error:
                return [f"Faktura {record.invoice.number}: {error.messages[0]}"]
        if upo is None:
            return [f"Faktura {record.invoice.number}: brak UPO"]
        self.archive.add_missing(period, SALES, f"UPO-{name}.xml", upo)
        return []


def _write(target: Path, content: bytes) -> None:
    partial = target.with_name(target.name + ".partial")
    partial.write_bytes(content)
    partial.replace(target)


def _safe_stem(filename: str) -> str:
    """A short ASCII name without path parts, kept recognisable (``Łódź.pdf`` -> ``Lodz``)."""
    stem = Path(filename.replace("\\", "/")).name
    stem = stem.rsplit(".", 1)[0] if "." in stem else stem
    stem = stem.replace("ł", "l").replace("Ł", "L")
    stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9_-]+", "-", stem).strip("-")[:60] or "plik"


def _stamp(name: str) -> datetime | None:
    found = re.search(r"_(\d{8}-\d{6})_", name)
    if not found:
        return None
    return datetime.strptime(found.group(1), STAMP)  # noqa: DTZ007 - local wall-clock stamps
