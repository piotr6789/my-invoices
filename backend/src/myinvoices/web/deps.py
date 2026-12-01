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
}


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


DbSession = Annotated[Session, Depends(get_session)]
Now = Annotated[datetime, Depends(get_clock)]
Today = Annotated[date, Depends(get_today)]
