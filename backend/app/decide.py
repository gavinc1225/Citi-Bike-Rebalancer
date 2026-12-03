"""Station decisions from the whole-day projection (replaces the +/-3 flow labels).

needed_bikes   fewest bikes to ADD now so expected missed pickups today <= missed_pickup_limit
docks_to_free  fewest bikes to REMOVE now so expected missed returns today <= missed_return_limit
spare_bikes    most bikes that can be REMOVED now without raising expected missed pickups by more than spare_harm
Label: Will run out / Will fill up / Has spare / Leave alone (any station with a `block` check is Leave alone).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

from app.audit import LiveStation
from app.config import cfg
from app.projection import K0, OFFSETS, StationProjection

WILL_RUN_OUT, WILL_FILL_UP, HAS_SPARE, LEAVE_ALONE = "Will run out", "Will fill up", "Has spare", "Leave alone"
MAX_K = int(OFFSETS.max())


@dataclass
class Decision:
    label: str
    urgent: bool
    needed_bikes: int
    docks_to_free: int
    spare_bikes: int
    chip: str  # "Needs 8 bikes before 5 pm"
    reason: str  # one line on why
    event_time: datetime | None = None  # likely empty / full time that drove the label


def clock_text(t: datetime) -> str:
    h = t.strftime("%I").lstrip("0")
    return f"{h} {t:%p}".lower() if t.minute == 0 else f"{h}:{t:%M} {t:%p}".lower()


def _first(ok: np.ndarray, limit: int) -> int | None:
    """Smallest k in 0..limit where the boolean array `ok` (indexed by k) is True."""
    for k in range(limit + 1):
        if ok[k]:
            return k
    return None


def decide(live: LiveStation, proj: StationProjection | None, as_of: datetime) -> Decision:
    lb = cfg().labels
    if live.blocked or proj is None:
        why = live.excluded_reason or "No data for this station."
        return Decision(LEAVE_ALONE, False, 0, 0, 0, "Leave alone", f"Skipped: {why}")

    mp, mr, valid = proj.mp_table, proj.mr_table, proj.valid
    # tables are indexed by offset k+K0: k > 0 means bikes added now, k < 0 means removed
    add_cap = min(live.docks, MAX_K) if live.can_dropoff else 0
    rem_cap = min(live.bikes, MAX_K) if live.can_pickup else 0

    ok_add = np.array([valid[K0 + k] and mp[K0 + k] <= lb.missed_pickup_limit for k in range(add_cap + 1)])
    needed = _first(ok_add, add_cap)
    needed_bikes = add_cap if needed is None and mp[K0] > lb.missed_pickup_limit else (needed or 0)

    ok_free = np.array([valid[K0 - k] and mr[K0 - k] <= lb.missed_return_limit for k in range(rem_cap + 1)])
    freed = _first(ok_free, rem_cap)
    docks_to_free = rem_cap if freed is None and mr[K0] > lb.missed_return_limit else (freed or 0)

    spare = 0
    for k in range(1, rem_cap + 1):
        if valid[K0 - k] and mp[K0 - k] <= mp[K0] + lb.spare_harm:
            spare = k
        else:
            break

    urgent_h = lb.urgent_hours
    soon = lambda t: t is not None and (t - as_of).total_seconds() <= urgent_h * 3600  # noqa: E731
    run_out = needed_bikes > 0 and add_cap > 0
    fill_up = docks_to_free > 0 and rem_cap > 0
    if run_out and fill_up:  # a station that reverses direction: lead with the bigger problem
        run_out, fill_up = (mp[K0] >= mr[K0]), (mp[K0] < mr[K0])

    now_like = lambda t: t is not None and (t - as_of).total_seconds() < 60  # noqa: E731  (already empty/full)
    if run_out:
        t = proj.empty_time
        when = "now" if now_like(t) else (f"before {clock_text(t)}" if t else "today")
        riders = max(1, round(proj.missed_pickups))
        if now_like(t):
            reason = f"Empty now; about {riders} riders would miss a bike today."
        else:
            reason = (f"Runs out around {clock_text(t)}; about {riders} riders would miss a bike." if t
                      else f"About {riders} riders would miss a bike today.")
        return Decision(WILL_RUN_OUT, soon(t), needed_bikes, docks_to_free, spare, f"Needs {needed_bikes} bikes {when}", reason, t)
    if fill_up:
        t = proj.full_time
        riders = max(1, round(proj.missed_returns))
        if now_like(t):
            head, reason = "Full now", f"Full now; about {riders} riders could not return a bike today."
        else:
            head = f"Will fill up around {clock_text(t)}" if t else "Will fill up"
            reason = (f"Fills up around {clock_text(t)}; about {riders} riders could not return a bike." if t
                      else f"About {riders} riders could not return a bike today.")
        return Decision(WILL_FILL_UP, soon(t), needed_bikes, docks_to_free, spare, f"{head}: free {docks_to_free} docks", reason, t)
    if spare > 0:
        return Decision(HAS_SPARE, False, 0, 0, spare, f"Take up to {spare} bikes", f"Stays stocked through today even with {spare} fewer bikes.")
    return Decision(LEAVE_ALONE, False, 0, 0, 0, "Leave alone", "No shortage or overflow expected today.")
