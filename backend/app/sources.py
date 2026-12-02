"""Source registry + eligibility rule (from the team's Hybrid AI studio decision: MODIFY).

Rule: only use a source whose status is current, whose authority is verified, and whose scope
matches the requested region and time period. Every decision carries a reason so responses can
list which sources were used and which were excluded, and why.

Owners (from the Hybrid AI dossier entry): field verifier Fatima, update owner Ryo,
review trigger Gavin.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

REGION = "JC/HB"  # Jersey City + Hoboken, the 108 stations in our trip data
LIVE_PERIOD = "live"
FEED_MAX_AGE_S = 300  # a GBFS feed older than 5 min is treated as stale (ttl is 60 s)


@dataclass(frozen=True)
class Source:
    source_id: str
    title: str
    status: str  # "current" | "archived" | "stale" | "" (unknown)
    authority: str  # "verified" | "unverified"
    region: str
    period: str  # "2026-09" for the trip month, "live" for real-time feeds
    effective_date: str
    owner: str


TRIP_DATA = Source(
    "S1", "Citi Bike Jersey City trip data, Sept 2026", "current", "verified", REGION, "2026-09",
    "2026-09-30", "Citi Bike System Data (Lyft)",
)
GBFS_INFO = Source(
    "G1", "Citi Bike GBFS station_information (capacity, location)", "current", "verified", REGION,
    LIVE_PERIOD, "live", "Citi Bike / Lyft GBFS",
)
GBFS_STATUS = Source(
    "G2", "Citi Bike GBFS station_status (bikes, docks, service state)", "current", "verified", REGION,
    LIVE_PERIOD, "live", "Citi Bike / Lyft GBFS",
)


def eligible(source: Source, region: str, period: str) -> tuple[bool, str]:
    """Apply the eligibility rule. Missing metadata excludes the source (documented over-filtering risk)."""
    if source.status != "current":
        return False, f"status is {source.status or 'missing'}, not current"
    if source.authority != "verified":
        return False, "authority is not verified"
    if source.region != region:
        return False, f"scope is {source.region}, not {region}"
    if source.period != period:
        return False, f"period is {source.period}, not {period}"
    return True, "eligible"


def live_status_source(feed_age_s: float | None) -> Source:
    """GBFS station_status with its status derived from the feed's age."""
    if feed_age_s is None:
        return replace(GBFS_STATUS, status="")
    return replace(GBFS_STATUS, status="current" if feed_age_s <= FEED_MAX_AGE_S else "stale")


def describe(sources: list[Source], region: str, period: str) -> dict:
    """Split sources into used / excluded lists for API responses."""
    used, excluded = [], []
    for s in sources:
        ok, reason = eligible(s, region, period)
        (used if ok else excluded).append({"id": s.source_id, "title": s.title, "reason": reason})
    return {"sources_used": used, "sources_excluded": excluded}
