"""The document archive: folders per month, what the app adds itself and what is imported."""

import io
import re
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from myinvoices.config import Settings
from myinvoices.db.repositories import InvoiceRepository
from myinvoices.domain.period import Period
from myinvoices.integrations.ksef.fake import FakeKsefClient
from myinvoices.main import refresh_archive
from myinvoices.services.archive import MAX_UPLOAD_BYTES, Archive, ArchiveService, UploadKind
from myinvoices.services.errors import ServiceError
from myinvoices.services.ksef_send import KsefSendService
from tests.integration.test_month_service import clock, issue, line, world

__all__ = ["world"]

OCTOBER = Period(2026, 10)
NOW = datetime(2026, 11, 5, 10, 0, tzinfo=UTC)


def upload(client: TestClient, kind: str = "dra", name: str = "potwierdzenie.pdf", **extra: str):
    return client.post(
        "/archive/upload",
        data={"period": "2026-12", "kind": kind, **extra},
        files={"file": (name, b"%PDF-1.4 test", "application/pdf")},
        follow_redirects=False,
    )


def test_accepted_invoices_are_archived_with_their_receipts(
    db_session: Session, world: dict[str, int], tmp_path: Path
) -> None:
    issue(db_session, world["acme"], date(2026, 10, 31), [line("Work", "10", "100.00")])
    record = InvoiceRepository(db_session).search()[0]
    archive = Archive(tmp_path / "archive")
    fake = FakeKsefClient(clock)
    service = ArchiveService(db_session, archive, tmp_path / "test.sqlite3", clock, fake, "fake")
    db_session.commit()

    assert service.refresh(OCTOBER) == []
    assert {f.folder for f in archive.files(OCTOBER)} == {"kopia-bazy"}  # not yet at KSeF

    KsefSendService(db_session, fake, clock).send(record.id)
    db_session.commit()
    assert service.refresh(OCTOBER) == []
    assert service.refresh(OCTOBER) == []  # running again adds no duplicates
    names = sorted(f.name for f in archive.files(OCTOBER) if f.folder == "sprzedaz")
    assert [n.split("-")[0] for n in names] == ["Faktura", "Faktura", "UPO"]
    assert (tmp_path / "archive" / "2026" / "10" / "sprzedaz").is_dir()
    assert len([f for f in archive.files(OCTOBER) if f.folder == "kopia-bazy"]) == 1


def test_imported_files_get_a_safe_name_and_only_they_can_be_removed(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    name = archive.add_upload(OCTOBER, UploadKind.DRA, "..\\..\\Zażółć łódź.PDF", b"x", NOW)
    assert name == "DRA_20261105-110000_Zazolc-lodz.pdf"  # Polish time
    archive.add_missing(OCTOBER, "koszty", "cost.xml", b"<x/>")
    with pytest.raises(ServiceError):
        archive.remove_upload(OCTOBER, "koszty/cost.xml")
    with pytest.raises(ServiceError):
        archive.remove_upload(OCTOBER, "../../secret")
    archive.remove_upload(OCTOBER, f"zus/{name}")
    assert [f.folder for f in archive.files(OCTOBER)] == ["koszty"]


@pytest.mark.parametrize(
    ("name", "content"),
    [("virus.exe", b"x"), ("empty.pdf", b""), ("big.pdf", b"x" * (MAX_UPLOAD_BYTES + 1))],
)
def test_unsuitable_files_are_refused(tmp_path: Path, name: str, content: bytes) -> None:
    with pytest.raises(ServiceError):
        Archive(tmp_path).add_upload(OCTOBER, UploadKind.OTHER, name, content, NOW)


def test_each_filing_leaves_one_jpk_file(tmp_path: Path) -> None:
    archive = Archive(tmp_path)
    archive.keep_jpk(OCTOBER, "v7m.xml", b"first", NOW)
    archive.keep_jpk(OCTOBER, "v7m.xml", b"second", NOW.replace(hour=11))
    assert len(archive.files(OCTOBER)) == 1  # the unfiled download was replaced
    archive.add_upload(OCTOBER, UploadKind.JPK_UPO, "upo.xml", b"<upo/>", NOW.replace(hour=12))
    archive.keep_jpk(OCTOBER, "v7m.xml", b"correction", NOW.replace(hour=13))
    assert len([f for f in archive.files(OCTOBER) if f.name.startswith("JPK_V7M_")]) == 2


def test_the_page_imports_lists_downloads_and_removes(client: TestClient) -> None:
    response = upload(client)
    assert response.headers["location"] == "/archive?period=2026-12&flash=file_added"
    page = client.get("/archive?period=2026-12").text
    assert "_potwierdzenie.pdf" in page
    assert "data/archive/2026/12" in page
    found = re.search(r'path=zus(?:/|%2F)([^"]+)', page)
    assert found
    path = f"zus/{found.group(1)}"
    got = client.get("/archive/file", params={"period": "2026-12", "path": path})
    assert got.content == b"%PDF-1.4 test"
    escape = {"period": "2026-12", "path": "../../myinvoices.sqlite3"}
    assert client.get("/archive/file", params=escape).status_code == 404
    bundle = zipfile.ZipFile(io.BytesIO(client.get("/archive/zip?period=2026-12").content))
    assert path in bundle.namelist()
    client.post("/archive/delete", data={"period": "2026-12", "path": path})
    assert "_potwierdzenie.pdf" not in client.get("/archive?period=2026-12").text


def test_a_refused_import_says_why(client: TestClient) -> None:
    response = upload(client, name="program.exe")
    assert response.status_code == 400
    assert "Dozwolone pliki" in response.text
    assert (
        client.post("/archive/delete", data={"period": "2026-12", "path": "x"}).status_code == 400
    )


def test_the_guide_offers_the_imports(client: TestClient) -> None:
    page = client.get("/settings/guide?period=2026-12").text
    assert page.count('action="/archive/upload"') == 3
    assert upload(client, back="guide").headers["location"].startswith("/settings/guide?period=")


def test_the_running_month_gets_its_folder_without_being_asked(
    client: TestClient, settings: Settings
) -> None:
    client.app.state.clock = lambda: datetime(2027, 1, 3, tzinfo=UTC)  # type: ignore[attr-defined]
    refresh_archive(client.app)  # type: ignore[arg-type]
    for month in ("2026/12", "2027/01"):
        assert (settings.archive_dir / month / "zus").is_dir()
    assert not (settings.archive_dir / "2026" / "11" / "zus").exists()


def test_a_file_replaced_while_listing_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    archive = Archive(tmp_path)
    archive.add_missing(OCTOBER, "koszty", "gone.xml", b"<x/>")
    real = Path.stat

    def vanishing(self: Path, **kwargs: bool):  # type: ignore[no-untyped-def]
        if self.name == "gone.xml":
            raise FileNotFoundError(self)
        return real(self, **kwargs)

    monkeypatch.setattr(Path, "stat", vanishing)
    assert archive.files(OCTOBER) == []
