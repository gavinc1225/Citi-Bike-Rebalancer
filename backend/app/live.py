"""Live Citi Bike GBFS feed for our 108 stations. Standard library only.

The feed is public aggregate station inventory (counts per station), not rider tracking.
`fetch_json` is the single network entry point so tests can replace it.
"""

from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass, field

from app.data import load
from app.sources import FEED_MAX_AGE_S

INFO_URL = "https://gbfs.lyft.com/gbfs/2.3/bkn/en/station_information.json"
STATUS_URL = "https://gbfs.lyft.com/gbfs/2.3/bkn/en/station_status.json"
TIMEOUT_S = 3
STATION_MAX_AGE_S = 30 * 60  # a station that has not reported for 30 min is not trusted
INFO_REFRESH_S = 6 * 3600  # station_information (capacity, ids) changes rarely


class FeedUnavailable(Exception):
    """The live feed cannot be used (unreachable, malformed, or too old)."""


@dataclass
class LiveStation:
    id: str  # our station id (GBFS short_name)
    bikes: int
    ebikes: int
    docks: int
    bikes_disabled: int
    capacity: int
    last_reported: int
    usable: bool
    excluded_reason: str | None


@dataclass
class LiveSnapshot:
    fetched_at: float
    last_updated: int
    feed_age_s: float
    stations: dict[str, LiveStation]
    excluded: dict[str, str] = field(default_factory=dict)  # station id -> reason


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "citibike-rebalancer-student-project"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.load(r)


_info_cache: tuple[float, dict[str, tuple[str, int]]] | None = None  # (time, gbfs uuid -> (short id, capacity))
_snapshot_cache: LiveSnapshot | None = None


def reset_cache() -> None:
    global _info_cache, _snapshot_cache
    _info_cache = None
    _snapshot_cache = None


def _station_index(now: float) -> dict[str, tuple[str, int]]:
    global _info_cache
    if _info_cache and now - _info_cache[0] < INFO_REFRESH_S:
        return _info_cache[1]
    ours = set(load().ids)
    info = fetch_json(INFO_URL)["data"]["stations"]
    index = {
        s["station_id"]: (s["short_name"], int(s.get("capacity") or 0))
        for s in info
        if s.get("short_name") in ours
    }
    _info_cache = (now, index)
    return index


def _check_station(raw: dict, capacity: int, now: float) -> str | None:
    if not raw.get("is_installed"):
        return "not installed"
    if not raw.get("is_renting") or not raw.get("is_returning"):
        return "not renting/returning"
    last = raw.get("last_reported")
    if not last:
        return "no last_reported timestamp"
    if now - last > STATION_MAX_AGE_S:
        return f"no report for {int((now - last) / 60)} min"
    if capacity <= 0:
        return "capacity unknown"
    return None


def get_snapshot(now: float | None = None) -> LiveSnapshot:
    """Return a fresh snapshot, or raise FeedUnavailable with the reason."""
    global _snapshot_cache
    now = time.time() if now is None else now
    if _snapshot_cache and now - _snapshot_cache.fetched_at < 30:
        return _snapshot_cache
    try:
        index = _station_index(now)
        feed = fetch_json(STATUS_URL)
    except Exception as exc:
        raise FeedUnavailable(f"could not reach the live feed ({type(exc).__name__})") from exc
    last_updated = feed.get("last_updated")
    if not isinstance(last_updated, int):
        raise FeedUnavailable("feed has no last_updated timestamp")
    age = now - last_updated
    if age > FEED_MAX_AGE_S:
        raise FeedUnavailable(f"feed is stale ({int(age)} s old, limit {FEED_MAX_AGE_S} s)")

    stations: dict[str, LiveStation] = {}
    excluded: dict[str, str] = {}
    for raw in feed["data"]["stations"]:
        entry = index.get(raw["station_id"])
        if entry is None:
            continue
        sid, capacity = entry
        reason = _check_station(raw, capacity, now)
        stations[sid] = LiveStation(
            id=sid,
            bikes=int(raw.get("num_bikes_available") or 0),
            ebikes=int(raw.get("num_ebikes_available") or 0),
            docks=int(raw.get("num_docks_available") or 0),
            bikes_disabled=int(raw.get("num_bikes_disabled") or 0),
            capacity=capacity,
            last_reported=int(raw.get("last_reported") or 0),
            usable=reason is None,
            excluded_reason=reason,
        )
        if reason:
            excluded[sid] = reason
    for sid in load().ids:
        if sid not in stations:
            excluded[sid] = "missing from the live feed"
    if not any(s.usable for s in stations.values()):
        raise FeedUnavailable("no station in the live feed passed the eligibility checks")
    _snapshot_cache = LiveSnapshot(now, last_updated, age, stations, excluded)
    return _snapshot_cache
