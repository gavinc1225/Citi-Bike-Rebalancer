"""Live Citi Bike GBFS feed for Jersey City and Hoboken stations. Standard library only.

Public aggregate station counts, not rider tracking. `fetch_json` is the single network entry point so
tests can replace it. The feed declares ttl = 60 s, so it is never polled faster than that.
"""

from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass, field

from app.audit import LiveStation, audit_station, missing_live
from app.config import cfg

INFO = "station_information.json"
STATUS = "station_status.json"
TIMEOUT_S = 3
INFO_REFRESH_S = 6 * 3600  # station_information (capacity, ids) changes rarely
SYSTEM_PREFIXES = ("JC", "HB")


class FeedUnavailable(Exception):
    """The live feed cannot be used (unreachable, malformed, or too old)."""


@dataclass
class LiveSnapshot:
    fetched_at: float
    last_updated: int
    feed_age_s: float
    stations: dict[str, LiveStation]
    extra: list[str] = field(default_factory=list)  # live stations that are not in the trip history

    @property
    def excluded(self) -> dict[str, str]:
        return {sid: s.excluded_reason for sid, s in self.stations.items() if s.blocked and s.excluded_reason}


def fetch_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "citibike-rebalancer-student-project"})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.load(r)


_info_cache: tuple[float, dict[str, dict]] | None = None  # (time, GBFS station_id -> info row)
_snapshot_cache: LiveSnapshot | None = None
_last_good: dict[str, LiveStation] = {}
_good_base: str | None = None


def reset_cache() -> None:
    global _info_cache, _snapshot_cache, _good_base
    _info_cache, _snapshot_cache, _good_base = None, None, None
    _last_good.clear()


def _feed(name: str) -> dict:
    """Fetch one GBFS file, trying each configured base URL (the one that worked last goes first)."""
    global _good_base
    bases = list(cfg().live.feed_urls)
    if _good_base in bases:
        bases.remove(_good_base)
        bases.insert(0, _good_base)
    last: Exception | None = None
    for base in bases:
        for attempt in range(2):  # one quick retry: connection resets happen
            try:
                data = fetch_json(base + name)
                _good_base = base
                return data
            except Exception as exc:  # retry, then try the next URL
                last = exc
                if attempt == 0:
                    time.sleep(0.3)
    raise FeedUnavailable(f"could not reach the live feed ({type(last).__name__})") from last


def _station_info(now: float) -> dict[str, dict]:
    global _info_cache
    if _info_cache and now - _info_cache[0] < INFO_REFRESH_S:
        return _info_cache[1]
    rows = _feed(INFO)["data"]["stations"]
    info = {s["station_id"]: s for s in rows if str(s.get("short_name") or "").startswith(SYSTEM_PREFIXES)}
    _info_cache = (now, info)
    return info


def _bool(v) -> bool:
    return bool(v) and v not in ("0", "false", "False")


def parse_station(info: dict, raw: dict) -> LiveStation:
    """One GBFS station (information + status rows) as a LiveStation. Booleans may be 0/1 or true/false."""
    return LiveStation(
        id=info["short_name"], name=info.get("name", ""), lat=float(info.get("lat", 0.0)), lng=float(info.get("lon", 0.0)),
        region=str(info.get("region_id")) if info.get("region_id") is not None else None,
        capacity=int(info.get("capacity") or 0),
        bikes=int(raw.get("num_bikes_available") or 0), ebikes=int(raw.get("num_ebikes_available") or 0),
        bikes_disabled=int(raw.get("num_bikes_disabled") or 0), docks=int(raw.get("num_docks_available") or 0),
        docks_disabled=int(raw.get("num_docks_disabled") or 0),
        installed=_bool(raw.get("is_installed", 1)), renting=_bool(raw.get("is_renting", 1)),
        returning=_bool(raw.get("is_returning", 1)), last_reported=int(raw.get("last_reported") or 0),
    )


def build_snapshot(info: dict[str, dict], status: dict, now: float, history_ids: set[str]) -> LiveSnapshot:
    """Audit a raw feed. Pure (no network): used by get_snapshot() and by tests with fixtures."""
    last_updated = status.get("last_updated")
    if not isinstance(last_updated, int):
        raise FeedUnavailable("feed has no last_updated timestamp")
    age = now - last_updated
    if age > cfg().audit.feed_max_age_seconds:
        raise FeedUnavailable(f"feed is stale ({int(age)} s old, limit {cfg().audit.feed_max_age_seconds} s)")

    stations: dict[str, LiveStation] = {}
    for raw in status["data"]["stations"]:
        row = info.get(raw["station_id"])
        if row is None:
            continue
        st = parse_station(row, raw)
        prev = _last_good.get(st.id)
        st.checks = audit_station(st, now, st.id in history_ids, prev)
        if any(c.code == "GLITCH" for c in st.checks):
            if prev is not None:  # keep the last good reading; the station stays blocked
                for f in ("bikes", "ebikes", "bikes_disabled", "docks", "docks_disabled", "capacity"):
                    setattr(st, f, getattr(prev, f))
                st.from_last_good = True
        else:
            _last_good[st.id] = LiveStation(**{**st.__dict__, "checks": []})
        stations[st.id] = st
    for sid in history_ids:
        if sid not in stations:
            stations[sid] = missing_live(sid)
    if not any(s.usable for s in stations.values()):
        raise FeedUnavailable("no station in the live feed passed the data checks")
    return LiveSnapshot(now, last_updated, age, stations, sorted(s for s in stations if s not in history_ids))


def get_snapshot(now: float | None = None) -> LiveSnapshot:
    """A fresh, audited snapshot, or FeedUnavailable with the reason. Cached for the feed's 60 s ttl."""
    global _snapshot_cache
    from app import history

    now = time.time() if now is None else now
    if _snapshot_cache and now - _snapshot_cache.fetched_at < cfg().live.poll_seconds:
        return _snapshot_cache
    info = _station_info(now)
    status = _feed(STATUS)
    snap = build_snapshot(info, status, now, set(history.load().ids))
    _snapshot_cache = snap
    return snap
