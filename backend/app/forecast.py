"""Window forecasts from the runtime bundle (historical mean default, GBM optional). Standard library only."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from app.constants import LABEL_THRESHOLD, TEST_END, TEST_START, is_offday
from app.data import load
from app.live import LiveSnapshot

Model = Literal["hist", "gbm"]


def window_hours(at: datetime, window: int) -> list[datetime]:
    start = at.replace(minute=0, second=0, microsecond=0)
    return [start + timedelta(hours=i) for i in range(window)]


def gbm_available(hours: list[datetime]) -> bool:
    return all(TEST_START <= h.date() <= TEST_END for h in hours)


def label_for(net: float) -> str:
    if net >= LABEL_THRESHOLD:
        return "surplus"
    if net <= -LABEL_THRESHOLD:
        return "deficit"
    return "balanced"


@dataclass
class StationForecast:
    dep: float
    arr: float
    net: float
    need: int  # round(net): positive = surplus to pick up, negative = deficit to fill
    label: str
    actual_net: int | None
    # Live mode only (None in replay): current inventory from the GBFS feed.
    bikes: int | None = None
    docks: int | None = None
    capacity: int | None = None
    expected_bikes: float | None = None
    usable: bool = True
    excluded_reason: str | None = None


@dataclass
class WindowForecast:
    hours: list[datetime]
    model_used: Model
    rows: dict[str, StationForecast]
    has_actual: bool
    source: str = "replay"  # "replay" (Sept trip data) or "live" (GBFS inventory + forecast flow)
    feed_age_s: float | None = None

    def need(self) -> dict[str, int]:
        return {sid: r.need for sid, r in self.rows.items()}

    def actual(self) -> dict[str, int]:
        return {sid: r.actual_net or 0 for sid, r in self.rows.items()}

    def counts(self) -> dict[str, int]:
        out = {"surplus": 0, "deficit": 0, "balanced": 0}
        for r in self.rows.values():
            out[r.label] += 1
        return out


def _hist_window(sid: str, hours: list[datetime]) -> list[float]:
    b = load()
    total = [0.0, 0.0, 0.0]
    for h in hours:
        dep, arr, net = b.hist[sid][int(is_offday(h.date()))][h.hour]
        total = [total[0] + dep, total[1] + arr, total[2] + net]
    return total


def _gbm_window(sid: str, hours: list[datetime]) -> list[float]:
    b = load()
    total = [0.0, 0.0, 0.0]
    for h in hours:
        i = b.gbm_index(h)
        if i is not None:
            dep, arr, net = b.gbm[sid][i]
            total = [total[0] + dep, total[1] + arr, total[2] + net]
    return total


def _actual_window(sid: str, hours: list[datetime]) -> int | None:
    b = load()
    idx = [b.hour_index(h) for h in hours]
    if any(i is None for i in idx):  # window leaves the month we have data for
        return None
    return sum(b.arr[sid][i] - b.dep[sid][i] for i in idx)  # type: ignore[index]


def forecast_window(at: datetime, window: int, model: Model = "hist") -> WindowForecast:
    hours = window_hours(at, window)
    model_used: Model = "gbm" if model == "gbm" and gbm_available(hours) else "hist"
    window_fn = _gbm_window if model_used == "gbm" else _hist_window
    rows: dict[str, StationForecast] = {}
    has_actual = True
    for sid in load().ids:
        dep, arr, net = window_fn(sid, hours)
        actual = _actual_window(sid, hours)
        has_actual = has_actual and actual is not None
        # round() is round-half-to-even, the same as the numpy rounding the A2 experiments used.
        rows[sid] = StationForecast(dep, arr, net, int(round(net)), label_for(net), actual)
    return WindowForecast(hours, model_used, rows, has_actual)


# ------------------------------------------------------------------ live mode (GBFS inventory)

NY = ZoneInfo("America/New_York")


def now_ny() -> datetime:
    """Current wall-clock time in New York as a naive datetime (the demand profiles use local hours)."""
    return datetime.now(NY).replace(tzinfo=None)


def live_need(bikes: int, docks: int, capacity: int, net: float, band: int = LABEL_THRESHOLD) -> int:
    """Bikes to move, given what is physically at the station now plus the forecast net flow.

    expected = bikes + net. A station is in trouble when it will end the window above
    capacity - band (overflow) or below band (running empty). The need can never exceed the bikes
    actually there to pick up (surplus) or the docks actually free to receive (deficit).
    """
    band = min(band, capacity // 3)
    expected = bikes + net
    high = capacity - band
    if expected > high:
        return min(bikes, math.ceil(expected - high))
    if expected < band:
        return -min(docks, math.ceil(band - expected))
    return 0


def _weighted_hours(now: datetime, window: int) -> list[tuple[datetime, float]]:
    """The `window` hours starting now, weighting the partial current hour by what is left of it."""
    start = now.replace(minute=0, second=0, microsecond=0)
    left = 1 - (now.minute + now.second / 60) / 60
    hours = [(start, left)] + [(start + timedelta(hours=i), 1.0) for i in range(1, window)]
    hours.append((start + timedelta(hours=window), 1 - left))
    return hours


def live_forecast(snapshot: LiveSnapshot, now: datetime, window: int) -> WindowForecast:
    b = load()
    weighted = _weighted_hours(now, window)
    rows: dict[str, StationForecast] = {}
    for sid in b.ids:
        dep = arr = 0.0
        for h, w in weighted:
            d, a, _ = b.hist[sid][int(is_offday(h.date()))][h.hour]
            dep += w * d
            arr += w * a
        net = arr - dep
        live = snapshot.stations.get(sid)
        if live is None or not live.usable:
            reason = live.excluded_reason if live else "missing from the live feed"
            rows[sid] = StationForecast(dep, arr, net, 0, "balanced", None, usable=False, excluded_reason=reason)
            continue
        need = live_need(live.bikes, live.docks, live.capacity, net)
        label = "surplus" if need > 0 else "deficit" if need < 0 else "balanced"
        rows[sid] = StationForecast(
            dep, arr, net, need, label, None,
            bikes=live.bikes, docks=live.docks, capacity=live.capacity,
            expected_bikes=live.bikes + net,
        )
    hours = window_hours(now, window)
    return WindowForecast(hours, "hist", rows, False, source="live", feed_age_s=snapshot.feed_age_s)
