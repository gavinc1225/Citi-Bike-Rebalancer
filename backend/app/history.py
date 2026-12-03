"""Runtime access to the 15-minute history profiles (app/runtime_data/history.json.gz)."""

from __future__ import annotations

import gzip
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from app.geo import haversine_km

HISTORY_PATH = Path(__file__).with_name("runtime_data") / "history.json.gz"
BINS = 96


@dataclass
class History:
    meta: dict
    stations: list[dict]
    ids: list[str]
    index: dict[str, int]
    dep: dict[str, np.ndarray]  # day type -> (stations, 96) expected departures per 15 min
    arr: dict[str, np.ndarray]
    n_days: dict[str, int]
    activity: dict[int, dict[str, np.ndarray]]  # interval seconds -> day type -> (stations, 97) cumulative |net change|

    @property
    def label(self) -> str:
        """'Oct 2026 weekdays': the source month and day type shown next to every forecast."""
        return self.meta["month"]

    def month_name(self) -> str:
        y, m = self.meta["month"].split("-")
        names = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
        return f"{names[int(m) - 1]} {y}"

    def month_long(self) -> str:
        names = "January February March April May June July August September October November December".split()
        return names[int(self.meta["month"].split("-")[1]) - 1]

    def source_label(self, day_type: str) -> str:
        return f"{self.month_name()} {'weekdays' if day_type == 'weekday' else 'weekends and holidays'}"

    def has(self, sid: str) -> bool:
        return sid in self.index

    def rates(self, sid: str, day_type: str, lat: float = 0.0, lng: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
        """(departures, arrivals) per 15-minute bin. A station with no history borrows its 5 nearest neighbours."""
        i = self.index.get(sid)
        if i is not None:
            return self.dep[day_type][i], self.arr[day_type][i]
        near = sorted(range(len(self.stations)), key=lambda j: haversine_km(lat, lng, self.stations[j]["lat"], self.stations[j]["lng"]))[:5]
        return self.dep[day_type][near].mean(axis=0), self.arr[day_type][near].mean(axis=0)

    def nearest_interval(self, seconds: float) -> int:
        return min(self.activity, key=lambda L: abs(L - seconds))

    def expected_activity(self, interval: int, day_type: str, minute: float, sids: list[str] | None = None) -> float:
        """Expected cumulative |net change| through `minute` of the day, summed over `sids` (default: all)."""
        cum = self.activity[interval][day_type]
        rows = cum if sids is None else cum[[self.index[s] for s in sids if s in self.index]]
        k = min(max(minute, 0.0), 1440.0) / 15.0
        lo = min(int(k), BINS - 1)
        frac = k - lo
        return float((rows[:, lo] * (1 - frac) + rows[:, lo + 1] * frac).sum())

    def full_day_activity(self, interval: int, day_type: str, sids: list[str] | None = None) -> float:
        return self.expected_activity(interval, day_type, 1440.0, sids)


@lru_cache(maxsize=1)
def load(path: Path | None = None) -> History:
    p = path or HISTORY_PATH
    if not p.exists():
        raise RuntimeError(f"missing {p}; run `make data` first")
    with gzip.open(p, "rt", encoding="utf-8") as f:
        return from_raw(json.load(f))


def from_raw(raw: dict) -> History:
    """A History from the dict written by pipeline.history_build (also used by tests to build one in memory)."""
    ids = [s["id"] for s in raw["stations"]]
    return History(
        meta=raw["meta"],
        stations=raw["stations"],
        ids=ids,
        index={s: i for i, s in enumerate(ids)},
        dep={dt: np.array(v["dep"]) for dt, v in raw["rates"].items()},
        arr={dt: np.array(v["arr"]) for dt, v in raw["rates"].items()},
        n_days={dt: v["n_days"] for dt, v in raw["rates"].items()},
        activity={int(L): {dt: np.array(a) for dt, a in per.items()} for L, per in raw["activity"].items()},
    )
