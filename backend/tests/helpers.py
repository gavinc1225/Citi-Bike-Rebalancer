"""Shared test helpers: a fake GBFS feed and snapshot builders. Tests never touch the network."""

from __future__ import annotations

import random
import time
from datetime import datetime

from app import clock, history, live
from app.clock import Clock

GROVE = dict(num_bikes_available=21, num_docks_available=7, num_bikes_disabled=4, num_docks_disabled=10)  # 21+7+14 = 42
WED_315 = datetime(2026, 12, 2, 15, 16)  # the Dec 2 screenshot moment


def info_rows(ids: list[str], capacity: int | dict = 30, extra_live_only: bool = False) -> dict[str, dict]:
    rows = {
        f"uuid-{sid}": {"station_id": f"uuid-{sid}", "short_name": sid, "name": f"Station {sid}", "lat": 40.72 + i * 1e-4,
                        "lon": -74.04 - i * 1e-4, "capacity": capacity.get(sid, 30) if isinstance(capacity, dict) else capacity, "region_id": "70" if sid.startswith("JC") else "311"}
        for i, sid in enumerate(ids)
    }
    if extra_live_only:  # a station our trip history has never seen (capacity 0), like JC141
        rows["uuid-new"] = {"station_id": "uuid-new", "short_name": "JC141", "name": "Port Liberte Ferry Terminal",
                            "lat": 40.69, "lon": -74.06, "capacity": 0, "region_id": "70"}
    return rows


def status_row(sid: str, now: float, bikes: int = 15, capacity: int = 30, **over) -> dict:
    row = {"station_id": f"uuid-{sid}", "is_installed": 1, "is_renting": 1, "is_returning": 1,
           "num_bikes_available": bikes, "num_ebikes_available": 0, "num_docks_available": capacity - bikes,
           "num_bikes_disabled": 0, "num_docks_disabled": 0, "last_reported": int(now) - 60}
    row.update(over)
    return row


def feed_status(rows: list[dict], now: float, age: float = 60) -> dict:
    return {"last_updated": int(now - age), "ttl": 60, "data": {"stations": rows}}


def snapshot_at(when: datetime, ids: list[str], *, bikes: int = 15, capacity: int | dict = 30, overrides: dict | None = None,
                age: float = 60, extra_live_only: bool = False, extra_rows: list[dict] | None = None, reset: bool = True):
    """A built (audited) snapshot at a fixed time. `overrides`: station id -> status fields to replace."""
    now = clock.to_ny(when).timestamp()
    info = info_rows(ids, capacity, extra_live_only)
    cap_of = (lambda s: capacity.get(s, 30)) if isinstance(capacity, dict) else (lambda s: capacity)
    rows = [status_row(s, now, bikes, cap_of(s), **(overrides or {}).get(s, {})) for s in ids] + (extra_rows or [])
    if extra_live_only:
        rows.append(status_row("new", now, 0, 0))
    if reset:
        live.reset_cache()
    return live.build_snapshot(info, feed_status(rows, now, age), now, set(history.load().ids))


def live_clock_at(when: datetime) -> Clock:
    return Clock("live", clock.to_ny(when))


class FakeFeed:
    """Stands in for live.fetch_json (dispatches on the file name). Per-station overrides replace the healthy row."""

    def __init__(self, ids: list[str], age_s: float = 60, bikes: int = 15, capacity: int = 30, extra_live_only: bool = False):
        self.ids, self.age_s, self.bikes, self.capacity, self.extra = ids, age_s, bikes, capacity, extra_live_only
        self.overrides: dict[str, dict] = {}
        self.caps: dict[str, int] = {}  # per-station capacity overrides
        self.fail = False

    def __call__(self, url: str) -> dict:
        if self.fail:
            raise OSError("network down")
        now = time.time()
        if url.endswith(live.INFO):
            caps = {i: self.caps.get(i, self.capacity) for i in self.ids}
            return {"data": {"stations": list(info_rows(self.ids, caps, self.extra).values())}}
        rows = [status_row(s, now, self.bikes, self.caps.get(s, self.capacity), **self.overrides.get(s, {})) for s in self.ids]
        if self.extra:
            rows.append(status_row("new", now, 0, 0))
        return feed_status(rows, now, self.age_s)


def random_fixture(rng: random.Random, ids: list[str], n: int = 12) -> tuple[list[str], dict, dict]:
    """A random live fixture (stations, status overrides, capacities): random counts and service flags."""
    chosen = rng.sample(ids, n)
    over: dict[str, dict] = {}
    caps: dict[str, int] = {}
    for sid in chosen:
        cap = rng.choice([10, 14, 21, 30, 42])
        bikes = rng.randint(0, cap)
        bd = rng.randint(0, 2) if rng.random() < 0.3 else 0
        dd = rng.randint(0, 4) if rng.random() < 0.3 else 0
        docks = max(0, cap - bikes - bd - dd)
        caps[sid] = cap
        over[sid] = dict(num_bikes_available=bikes, num_docks_available=docks, num_bikes_disabled=bd, num_docks_disabled=dd)
        if rng.random() < 0.08:
            over[sid]["is_renting"] = 0
        if rng.random() < 0.08:
            over[sid]["is_returning"] = False
    return chosen, over, caps
