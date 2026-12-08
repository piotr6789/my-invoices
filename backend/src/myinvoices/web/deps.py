"""Request-scoped dependencies: database session, clock and flash messages."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, datetime
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

FLASH_MESSAGES = {
    "draft_saved": "Szkic zapisany",
    "issued": "Faktura wystawiona",
    "draft_deleted": "Szkic usunięty",
    "contractor_saved": "Kontrahent zapisany",
    "contractor_deleted": "Kontrahent usunięty",
    "settings_saved": "Ustawienia zapisane",
    "ksef_sent": "Faktura wysłana do KSeF",
    "ksef_refreshed": "Status z KSeF odświeżony",
    "ksef_pending": "Faktura u KSeF, jeszcze przetwarzana: sprawdź status za chwilę",
    "ksef_rejected": "KSeF odrzucił fakturę, powód na stronie faktury",
    "deleted": "Usunięto",
    "file_added": "Plik dodany do archiwum",
    "reopened": "Faktura wróciła do szkicu: popraw ją i wystaw ponownie",
    "accounts_partial": "Zapisane, ale nie wszystkie rachunki są uzupełnione",
}

# Flash keys that are not a plain success.
FLASH_LEVELS = {"ksef_pending": "warning", "accounts_partial": "warning", "ksef_rejected": "error"}


async def keep_form(request: Request) -> None:
    """Remember what was submitted, so that a refused form comes back as it was typed."""
    if request.method == "POST":
        request.state.form = {k: str(v) for k, v in (await request.form()).items()}


def get_session(request: Request) -> Iterator[Session]:
    """One transaction per request: commit on success, roll back on any error."""
    factory = request.app.state.session_factory
    if factory is None:
        raise HTTPException(status_code=503, detail="Baza danych jest niedostępna")
    session: Session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_clock(request: Request) -> datetime:
    clock = request.app.state.clock
    now: datetime = clock()
    return now


def get_today(request: Request) -> date:
    return get_clock(request).date()


# "function" scope: the commit happens before the response is sent. With the default scope the
# browser could follow a redirect before the data was stored and show the old (empty) fields.
DbSession = Annotated[Session, Depends(get_session, scope="function")]
Now = Annotated[datetime, Depends(get_clock)]
Today = Annotated[date, Depends(get_today)]
