"""Feed audit: per-station data checks. `block` keeps a station out of planning; `warn` shows a badge.

Pure functions over plain dataclasses, so tests need no network.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.config import cfg

Severity = Literal["block", "warn"]
Direction = Literal["both", "pickup", "dropoff"]

CODES = (
    "STALE", "NOT_RENTING", "NOT_RETURNING", "NOT_INSTALLED", "NO_CAPACITY",
    "UNACCOUNTED_DOCKS", "OVERFLOW", "GLITCH", "NO_HISTORY", "MISSING_LIVE",
)


@dataclass(frozen=True)
class Check:
    code: str
    severity: Severity
    message: str
    direction: Direction = "both"  # which side of a move a block applies to

    def to_dict(self) -> dict:
        return {"code": self.code, "severity": self.severity, "message": self.message, "direction": self.direction}


@dataclass
class LiveStation:
    id: str
    name: str = ""
    lat: float = 0.0
    lng: float = 0.0
    region: str | None = None
    capacity: int = 0
    bikes: int = 0  # num_bikes_available (includes e-bikes)
    ebikes: int = 0
    bikes_disabled: int = 0
    docks: int = 0  # num_docks_available
    docks_disabled: int = 0
    installed: bool = True
    renting: bool = True
    returning: bool = True
    last_reported: int = 0
    checks: list[Check] = field(default_factory=list)
    from_last_good: bool = False  # values were replaced by the previous good snapshot after a GLITCH

    @property
    def usable_slots(self) -> int:
        """Positions a rider can actually use right now: bikes plus free docks."""
        return self.bikes + self.docks

    @property
    def out_of_service(self) -> int:
        return self.bikes_disabled + self.docks_disabled

    @property
    def unaccounted(self) -> int:
        return self.capacity - self.bikes - self.docks - self.out_of_service

    @property
    def blocked(self) -> bool:
        return any(c.severity == "block" and c.direction == "both" for c in self.checks)

    @property
    def usable(self) -> bool:
        return not self.blocked

    @property
    def can_pickup(self) -> bool:
        return not any(c.severity == "block" and c.direction in ("both", "pickup") for c in self.checks)

    @property
    def can_dropoff(self) -> bool:
        return not any(c.severity == "block" and c.direction in ("both", "dropoff") for c in self.checks)

    @property
    def excluded_reason(self) -> str | None:
        first = next((c for c in self.checks if c.severity == "block"), None)
        return first.message if first else None

    @property
    def warnings(self) -> list[Check]:
        return [c for c in self.checks if c.severity == "warn"]


def audit_station(st: LiveStation, now_epoch: float, in_history: bool, prev: LiveStation | None = None) -> list[Check]:
    """Run every check on one live station. `prev` is the previous good snapshot of the same station."""
    a = cfg().audit
    out: list[Check] = []

    if min(st.bikes, st.docks, st.bikes_disabled, st.docks_disabled, st.ebikes) < 0:
        out.append(Check("GLITCH", "block", "The feed reported a negative count, so the last good reading is used and the station is skipped."))
    elif prev is not None and prev.capacity > 0 and abs(st.bikes - prev.bikes) > prev.capacity:
        out.append(Check("GLITCH", "block", "The bike count jumped by more than the station can hold in one update, so it is skipped."))

    age_min = (now_epoch - st.last_reported) / 60 if st.last_reported else float("inf")
    if age_min > a.stale_minutes:
        never = age_min > 60 * 24 * 365  # an empty or epoch-zero timestamp means the station never reported
        shown = "has never reported" if never else f"last reported {int(age_min)} min ago"
        out.append(Check("STALE", "block", f"This station {shown} (limit {a.stale_minutes} min)."))
    if not st.installed:
        out.append(Check("NOT_INSTALLED", "block", "The station is not installed."))
    if not st.renting:
        out.append(Check("NOT_RENTING", "block", "The station is not renting bikes right now.", "pickup"))
    if not st.returning:
        out.append(Check("NOT_RETURNING", "block", "The station is not accepting returns right now.", "dropoff"))
    if st.capacity <= 0:
        out.append(Check("NO_CAPACITY", "block", "The station has no capacity listed."))
    else:
        if abs(st.unaccounted) > a.unaccounted_tolerance:
            out.append(Check("UNACCOUNTED_DOCKS", "warn", f"{abs(st.unaccounted)} docks are unaccounted for (not bikes, free docks or out of service)."))
        if st.bikes > st.capacity:
            out.append(Check("OVERFLOW", "warn", "More bikes than docks: overflow parking is in use."))
    if not in_history:
        out.append(Check("NO_HISTORY", "warn", "New station with no trip history; its forecast uses nearby stations."))
    return out


def missing_live(station_id: str, name: str = "", lat: float = 0.0, lng: float = 0.0) -> LiveStation:
    st = LiveStation(station_id, name, lat, lng)
    st.checks = [Check("MISSING_LIVE", "block", "The station is in our trip history but missing from the live feed.")]
    return st


def summarize(stations: dict[str, LiveStation]) -> dict[str, int]:
    counts = {c: 0 for c in CODES}
    for st in stations.values():
        for c in st.checks:
            counts[c.code] = counts.get(c.code, 0) + 1
    return counts
