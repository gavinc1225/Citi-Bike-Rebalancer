"""One clock for the whole app.

Every response is computed from a single `as_of` (timezone-aware, New York). In live mode it is the
current time; in replay mode it is the time the user selected. Nothing else in the backend or the
frontend decides what "now" is.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Iterator, Literal
from zoneinfo import ZoneInfo

from app.config import cfg

Mode = Literal["live", "replay"]
_frozen: datetime | None = None


def tz() -> ZoneInfo:
    return ZoneInfo(cfg().timezone)


def to_ny(dt: datetime) -> datetime:
    """Make any datetime timezone-aware in New York (naive values are taken as New York wall-clock)."""
    return dt.replace(tzinfo=tz()) if dt.tzinfo is None else dt.astimezone(tz())


def now() -> datetime:
    """Current New York time (or the frozen test time)."""
    return _frozen if _frozen is not None else datetime.now(tz())


@contextmanager
def freeze(at: datetime) -> Iterator[datetime]:
    """Tests only: pin 'now' to a fixed time."""
    global _frozen
    prev, _frozen = _frozen, to_ny(at)
    try:
        yield _frozen
    finally:
        _frozen = prev


@dataclass(frozen=True)
class Clock:
    mode: Mode
    as_of: datetime  # timezone-aware, America/New_York

    @property
    def iso(self) -> str:
        return self.as_of.isoformat(timespec="seconds")

    @property
    def label(self) -> str:
        """'Wed 3:16 pm'"""
        h = self.as_of.strftime("%I:%M %p").lstrip("0").lower()
        return f"{self.as_of:%a} {h}"

    @property
    def minute_of_day(self) -> float:
        a = self.as_of
        return a.hour * 60 + a.minute + a.second / 60


def live_clock() -> Clock:
    return Clock("live", now())


def replay_clock(at: datetime) -> Clock:
    return Clock("replay", to_ny(at))
