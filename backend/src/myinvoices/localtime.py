"""The owner's wall-clock time.

Containers run in UTC, so "the system's local time" is the wrong one there. Everything the owner
reads, and every "today" that dates a document, uses Polish time; the database stays in UTC.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

LOCAL_TZ = ZoneInfo("Europe/Warsaw")


def now() -> datetime:
    return datetime.now(LOCAL_TZ)


def to_local(moment: datetime) -> datetime:
    return moment.astimezone(LOCAL_TZ)
