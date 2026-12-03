"""Today's pace: how busy today is compared with the history for the same day type.

Live activity = sum of |change in total bikes| per station between consecutive snapshots, counted over the
period the recordings cover. Total bikes (available + disabled) means a bike going out of service is not
counted as a trip. A jump of 5+ bikes in one interval is a truck or valet, not riders: it is logged as an
operator move and left out. The expected value is built the same way from the history month (same
interval length, same statistic), so the two are comparable.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from datetime import datetime

from app.clock import to_ny
from app.config import cfg
from app.history import History

# (last_updated epoch, bikes_available, bikes_disabled, flags csv)
Series = dict[str, list[tuple[int, int, int, str]]]


@dataclass
class Pace:
    value: float = 1.0
    live_so_far: float = 0.0
    expected_so_far: float = 0.0
    source: str = "typical"  # "live" | "typical"
    reason: str = ""
    coverage_minutes: float = 0.0
    interval_seconds: float = 0.0
    stations_used: int = 0
    day_type: str = "weekday"
    operator_moves: list[tuple[str, int, int]] = field(default_factory=list)  # (station, last_updated, delta)

    def label(self, history: History) -> str:
        if self.source != "live":
            return f"Typical {history.source_label(self.day_type)} (no live history yet for today)"
        kind = "weekday" if self.day_type == "weekday" else "weekend or holiday"
        return f"Today is running at {round(self.value * 100)}% of a typical {history.month_long()} {kind}"

    def to_dict(self, history: History) -> dict:
        return {
            "value": round(self.value, 3), "source": self.source, "reason": self.reason,
            "live_so_far": round(self.live_so_far, 1), "expected_so_far": round(self.expected_so_far, 1),
            "coverage_minutes": round(self.coverage_minutes), "interval_seconds": round(self.interval_seconds),
            "stations_used": self.stations_used, "operator_moves_today": len(self.operator_moves),
            "label": self.label(history),
        }


def _typical(day_type: str, reason: str) -> Pace:
    return Pace(day_type=day_type, reason=reason)


def pace_from_series(series: Series, history: History, as_of: datetime, day_type: str) -> Pace:
    """Pace from today's snapshots. Falls back to 1.0 ("typical") when there is not enough recorded history."""
    p = cfg().pace
    as_of = to_ny(as_of)
    day_start = as_of.replace(hour=p.day_start_hour, minute=0, second=0, microsecond=0)
    lo, hi = int(day_start.timestamp()), int(as_of.timestamp())
    times = sorted({t for rows in series.values() for (t, *_rest) in rows if lo <= t <= hi})
    if len(times) < 3:
        return _typical(day_type, "fewer than 3 live snapshots today")
    diffs = [b - a for a, b in zip(times, times[1:])]
    interval = statistics.median(diffs)
    max_gap = 3 * interval
    # Only intervals that were actually recorded count; a gap (collector off) is left out of BOTH sides.
    good = [(a, b) for a, b in zip(times, times[1:]) if b - a <= max_gap]
    coverage = sum(b - a for a, b in good) / 60
    if coverage < p.min_coverage_minutes:
        return _typical(day_type, f"only {coverage:.0f} min of live history today (need {p.min_coverage_minutes})")

    live_by_station: dict[str, float] = {}
    pairs_by_station: dict[str, int] = {}
    moves: list[tuple[str, int, int]] = []
    for sid, rows in series.items():
        rows = [r for r in rows if lo <= r[0] <= hi]
        total = 0.0
        pairs = 0
        for a, b in zip(rows, rows[1:]):
            if b[0] - a[0] > max_gap or "STALE" in a[3] + b[3] or "GLITCH" in a[3] + b[3] or "MISSING_LIVE" in a[3] + b[3]:
                continue
            delta = (b[1] + b[2]) - (a[1] + a[2])
            if abs(delta) >= p.operator_move_cutoff:
                moves.append((sid, b[0], delta))
                continue
            total += abs(delta)
            pairs += 1
        live_by_station[sid] = total
        pairs_by_station[sid] = pairs
    most = max(pairs_by_station.values(), default=0)
    used = [s for s, n in pairs_by_station.items() if most and n >= 0.8 * most and s in history.index]
    if not used:
        return _typical(day_type, "no station has enough clean snapshot pairs")

    L = history.nearest_interval(interval)

    def minute(t: int) -> float:
        d = to_ny(datetime.fromtimestamp(t, as_of.tzinfo))
        return d.hour * 60 + d.minute + d.second / 60

    expected = sum(history.expected_activity(L, day_type, minute(b), used) - history.expected_activity(L, day_type, minute(a), used)
                   for a, b in good)
    live = sum(live_by_station[s] for s in used)
    c = p.prior_fraction * history.full_day_activity(L, day_type, used)
    value = min(max((live + c) / (expected + c), p.clip_min), p.clip_max)
    return Pace(value, live, expected, "live", "", coverage, interval, len(used), day_type, moves)
