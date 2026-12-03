"""Station state engine: one consistent picture per station.

What is there now (live) + how busy today is (pace) + where the station is heading through midnight (newest
trip history x pace, bounded by real capacity) + what to do about it. `evaluate()` is pure: tests pass a
fixture snapshot, a clock and a pace, and need no network.
"""

from __future__ import annotations

from dataclasses import dataclass

from app import config
from app.audit import LiveStation, summarize
from app.clock import Clock
from app.config import cfg
from app.decide import HAS_SPARE, LEAVE_ALONE, WILL_FILL_UP, WILL_RUN_OUT, Decision, decide
from app.history import History
from app.live import LiveSnapshot
from app.pace import Pace
from app.projection import StationInput, StationProjection, simulate

LABELS = (WILL_RUN_OUT, WILL_FILL_UP, HAS_SPARE, LEAVE_ALONE)


@dataclass
class StationState:
    live: LiveStation
    proj: StationProjection | None
    decision: Decision
    role: str | None
    has_history: bool


@dataclass
class EngineResult:
    clock: Clock
    day_type: str
    pace: Pace
    history: History
    last_updated: int
    feed_age_s: float
    states: dict[str, StationState]

    def counts(self) -> dict[str, int]:
        out = {label: 0 for label in LABELS}
        for s in self.states.values():
            out[s.decision.label] += 1
        return out


_cache: dict[tuple, EngineResult] = {}


def evaluate(snapshot: LiveSnapshot, history: History, clock: Clock, pace: Pace, use_cache: bool = True) -> EngineResult:
    day_type = config.day_type(clock.as_of.date())
    key = (snapshot.last_updated, clock.mode, int(clock.minute_of_day // 5), clock.as_of.date(), round(pace.value, 2), history.meta["month"])
    if use_cache and key in _cache:
        return _cache[key]

    inputs, order = [], []
    for sid, live in snapshot.stations.items():
        if live.blocked or live.usable_slots <= 0:
            continue
        dep, arr = history.rates(sid, day_type, live.lat, live.lng)
        inputs.append(StationInput(sid, live.bikes, live.usable_slots, dep, arr))
        order.append(sid)
    projections = simulate(inputs, clock.as_of, pace.value)

    roles = {s["id"]: s["role"] for s in history.stations}
    states = {
        sid: StationState(live, projections.get(sid), decide(live, projections.get(sid), clock.as_of), roles.get(sid), history.has(sid))
        for sid, live in snapshot.stations.items()
    }
    result = EngineResult(clock, day_type, pace, history, snapshot.last_updated, snapshot.feed_age_s, states)
    if use_cache:
        if len(_cache) > 4:
            _cache.pop(next(iter(_cache)))
        _cache[key] = result
    return result


def clear_cache() -> None:
    _cache.clear()


def _t(t) -> str | None:
    return t.isoformat(timespec="seconds") if t is not None else None


def now_block(live: LiveStation) -> dict:
    return {
        "bikes": live.bikes, "ebikes": live.ebikes, "docks_free": live.docks, "out_of_service": live.out_of_service,
        "bikes_disabled": live.bikes_disabled, "docks_disabled": live.docks_disabled, "capacity": live.capacity,
        "usable_slots": live.usable_slots, "unaccounted": live.unaccounted,
    }


def summary(result: EngineResult, sid: str) -> dict:
    """Compact per-station record for the map and list (no series)."""
    s = result.states[sid]
    live, p, d = s.live, s.proj, s.decision
    out = {
        "id": sid, "name": live.name or sid, "lat": live.lat, "lng": live.lng, "role": s.role,
        "label": d.label, "urgent": d.urgent, "chip": d.chip, "reason": d.reason,
        "needed_bikes": d.needed_bikes, "docks_to_free": d.docks_to_free, "spare_bikes": d.spare_bikes,
        "now": now_block(live),
        "checks": [c.to_dict() for c in live.checks],
        "has_history": s.has_history,
        "forecast_source": result.history.source_label(result.day_type),
        "projection": None,
    }
    if p is not None:
        out["projection"] = {
            "prob_empty": round(p.prob_empty, 3), "prob_full": round(p.prob_full, 3),
            "empty_time": _t(p.empty_time), "full_time": _t(p.full_time),
            "expected_departures": round(p.expected_departures, 2), "expected_arrivals": round(p.expected_arrivals, 2),
            "missed_pickups": round(p.missed_pickups, 3), "missed_returns": round(p.missed_returns, 3),
            "expected_end": round(p.expected_end, 2),
        }
    return out


def detail(result: EngineResult, sid: str, actual_today: list[dict] | None = None) -> dict:
    """Full card data: summary + projection curves + today's actual counts so far."""
    out = summary(result, sid)
    p = result.states[sid].proj
    out["as_of"] = result.clock.iso
    out["as_of_label"] = result.clock.label
    out["pace"] = result.pace.to_dict(result.history)
    if p is not None:
        out["series"] = {
            "times": [t.isoformat(timespec="seconds") for t in p.times],
            "mean": [round(float(x), 2) for x in p.mean], "p10": [round(float(x), 2) for x in p.p10],
            "p90": [round(float(x), 2) for x in p.p90], "empty_line": 0, "full_line": p.usable,
        }
    out["actual_today"] = actual_today or []
    return out
