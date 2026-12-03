"""Consistency invariants: the numbers on a response must not contradict each other.

1. One `as_of` per response; every time field and window is computed from it.
2. bikes + free docks + out of service reconciles with capacity, or carries an explicit check code.
3. Every projected count is within [0, usable_slots].
4. The card's numbers reconcile: start + arrivals - missed returns - departures + missed pickups = expected end.
5. Labels agree with numbers.
6. Stations with a `block` check never appear in a plan.
7. Every displayed forecast names its source month and day type ("Oct 2026 weekdays").

In development a violation raises InvariantViolation; in production it is logged and the station falls back to
"Leave alone" with a warning.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime

from app.config import cfg

EPS = 0.02
SOURCE_RE = re.compile(r"^[A-Z][a-z]{2} \d{4} (weekdays|weekends and holidays)$")
EXPLAINED_UNACCOUNTED = {"UNACCOUNTED_DOCKS", "OVERFLOW", "NO_CAPACITY", "GLITCH", "MISSING_LIVE", "NOT_INSTALLED", "STALE"}


class InvariantViolation(Exception):
    def __init__(self, violations: list[str]):
        super().__init__("; ".join(violations))
        self.violations = violations


def strict() -> bool:
    """Raise in development and tests; degrade gracefully in production (Vercel sets VERCEL=1)."""
    return not (os.environ.get("VERCEL") or os.environ.get("REBALANCER_ENV") == "production")


def _same_instant(a: str, b: str) -> bool:
    return datetime.fromisoformat(a) == datetime.fromisoformat(b)


def check_station(d: dict, as_of: str | None = None) -> list[str]:
    sid, v = d["id"], []
    now, checks = d["now"], {c["code"] for c in d["checks"]}
    blocked = any(c["severity"] == "block" and c["direction"] == "both" for c in d["checks"])

    # 2. counts reconcile with capacity, or the gap is explained by a check code
    if now["capacity"] > 0 and abs(now["unaccounted"]) > cfg().audit.unaccounted_tolerance and not (checks & EXPLAINED_UNACCOUNTED):
        v.append(f"{sid}: {now['unaccounted']} docks unaccounted for with no check code")
    if now["bikes"] + now["docks_free"] + now["out_of_service"] + now["unaccounted"] != now["capacity"]:
        v.append(f"{sid}: bikes + docks + out of service + unaccounted != capacity")

    p, series = d.get("projection"), d.get("series")
    if series:
        # 1. the series starts at as_of and every time is on or after it
        times = [datetime.fromisoformat(t) for t in series["times"]]
        if as_of and not _same_instant(series["times"][0], as_of):
            v.append(f"{sid}: projection starts at {series['times'][0]}, not as_of {as_of}")
        if any(b < a for a, b in zip(times, times[1:])):
            v.append(f"{sid}: projection times are not increasing")
        # 3. bounds
        usable = now["usable_slots"]
        for name in ("mean", "p10", "p90"):
            if min(series[name]) < -EPS or max(series[name]) > usable + EPS:
                v.append(f"{sid}: projected {name} leaves [0, {usable}]")
    if p:
        usable = now["usable_slots"]
        # 4. reconciliation
        end = now["bikes"] + p["expected_arrivals"] - p["missed_returns"] - p["expected_departures"] + p["missed_pickups"]
        if abs(end - p["expected_end"]) > 0.05:
            v.append(f"{sid}: card does not reconcile ({end:.2f} vs expected end {p['expected_end']:.2f})")
        if not (-EPS <= p["expected_end"] <= usable + EPS):
            v.append(f"{sid}: expected end {p['expected_end']} outside [0, {usable}]")
        for key in ("empty_time", "full_time"):
            if p[key] and as_of and datetime.fromisoformat(p[key]) < datetime.fromisoformat(as_of):
                v.append(f"{sid}: {key} is before as_of")

    # 5. labels agree with numbers
    label, need, free, spare = d["label"], d["needed_bikes"], d["docks_to_free"], d["spare_bikes"]
    if label == "Will run out" and need <= 0:
        v.append(f"{sid}: 'Will run out' but needed_bikes = {need}")
    if label == "Will fill up" and free <= 0:
        v.append(f"{sid}: 'Will fill up' but docks_to_free = {free}")
    if label == "Has spare" and (spare <= 0 or need > 0 or free > 0):
        v.append(f"{sid}: 'Has spare' but spare={spare}, needed={need}, docks_to_free={free}")
    if label == "Leave alone" and (need > 0 or free > 0) and not blocked:
        v.append(f"{sid}: 'Leave alone' but needed={need}, docks_to_free={free}")
    if blocked and label != "Leave alone":
        v.append(f"{sid}: blocked station is labelled {label!r}")

    # 7. source named
    if d.get("projection") is not None and not SOURCE_RE.match(d.get("forecast_source") or ""):
        v.append(f"{sid}: forecast source not named ({d.get('forecast_source')!r})")
    return v


def check_state(resp: dict) -> list[str]:
    v = []
    # 1. one as_of
    if "as_of" not in resp:
        v.append("response has no as_of")
    for s in resp["stations"]:
        v += check_station(s, resp.get("as_of"))
    return v


def check_plan(resp: dict, stations: dict[str, dict]) -> list[str]:
    """`stations`: id -> summary dict of every station in the engine result."""
    v = []
    if "as_of" not in resp:
        v.append("plan has no as_of")
    picks, drops = set(), set()
    for step in resp["steps"]:
        for sid in (step.get("from"), step["to"]):
            st = stations.get(sid) if sid else None
            if st and any(c["severity"] == "block" and c["direction"] == "both" for c in st["checks"]):
                v.append(f"plan uses blocked station {sid}")
        if step["kind"] == "walk":
            picks.add(step["to"])
        elif step["kind"] == "ride":
            drops.add(step["to"])
    if picks & drops:
        v.append(f"stations are both pickup and drop-off: {sorted(picks & drops)}")
    return v


def quarantine(station: dict, violations: list[str]) -> dict:
    """Production fallback: a station that broke an invariant is shown as 'Leave alone' with a warning."""
    station.update(label="Leave alone", urgent=False, needed_bikes=0, docks_to_free=0, spare_bikes=0, chip="Leave alone",
                   reason="Skipped: the numbers for this station did not pass our consistency checks.")
    station["checks"] = station["checks"] + [{"code": "INVARIANT", "severity": "block", "direction": "both",
                                              "message": "Numbers failed a consistency check; the station is skipped."}]
    return station


def enforce_state(resp: dict) -> dict:
    """Run the invariants on a state response. Raise in dev; quarantine offending stations in production."""
    bad = {s["id"]: check_station(s, resp.get("as_of")) for s in resp["stations"]}
    bad = {k: v for k, v in bad.items() if v}
    top = check_state({**resp, "stations": []})
    if strict() and (bad or top):
        raise InvariantViolation(top + [x for vs in bad.values() for x in vs])
    if bad:
        print(json.dumps({"event": "rebalancer", "kind": "invariant", "stations": list(bad)}), flush=True)
        resp["stations"] = [quarantine(s, bad[s["id"]]) if s["id"] in bad else s for s in resp["stations"]]
    return resp
