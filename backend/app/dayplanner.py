"""Whole-day planner: value-per-minute greedy search where a move's value is the drop in expected missed
pickups + missed returns for the rest of the day at the two stations involved.

A pickup comes from a station that has spare bikes (or will fill up) and does not make its own day worse;
a drop-off goes to a station that will run out and has a free dock. No station is both a pickup and a
drop-off in one plan. If no move has positive value the answer is "No moves needed right now".
Each candidate is scored by looking up the simulated day at the new bike count (the same simulation,
same random numbers), so the plan is re-evaluated after every chosen move.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.audit import LiveStation
from app.config import cfg
from app.decide import HAS_SPARE, WILL_FILL_UP, WILL_RUN_OUT
from app.geo import haversine_km
from app.planner import Step
from app.projection import K0, OFFSETS, StationProjection

MAX_K = int(OFFSETS.max())


@dataclass
class DayMove:
    pickup: str
    dropoff: str
    walk_km: float
    ride_km: float
    minutes: float
    value: float  # expected missed trips avoided for the rest of today
    score: float  # value per minute


def _cost(p: StationProjection, off: int) -> float | None:
    """Expected missed pickups + returns today if this station held `off` more bikes than now (None if impossible)."""
    k = K0 + off
    if not (0 <= k < len(OFFSETS)) or not p.valid[k]:
        return None
    return float(p.mp_table[k] + p.mr_table[k])


def _pickup_harm(p: StationProjection, off: int) -> float:
    return float(p.mp_table[K0 + off] - p.mp_table[K0])


def move_minutes(walk_km: float, ride_km: float) -> float:
    pl = cfg().planner
    return 60 * (walk_km / pl.walk_kmh + ride_km / pl.ride_kmh) + pl.overhead_min


def plan_day(
    states: dict, start: tuple[float, float], moves: int | None = None, max_walk_km: float | None = None
) -> list[DayMove]:
    """`states`: station id -> object with .live (LiveStation), .proj (StationProjection | None), .decision."""
    pl = cfg().planner
    moves = pl.moves if moves is None else moves
    max_walk = pl.max_walk_km if max_walk_km is None else max_walk_km
    off: dict[str, int] = {}
    picks: set[str] = set()
    drops: set[str] = set()
    pos = start
    plan: list[DayMove] = []
    for _ in range(moves):
        best: DayMove | None = None
        pickups = []
        for sid, st in states.items():
            live: LiveStation = st.live
            if st.proj is None or sid in drops or not live.can_pickup:
                continue
            if st.decision.label not in (HAS_SPARE, WILL_FILL_UP):
                continue
            o = off.get(sid, 0)
            if live.bikes + o < 1 or o - 1 < -MAX_K or _pickup_harm(st.proj, o - 1) > pl.pickup_harm_tolerance:
                continue
            walk = haversine_km(pos[0], pos[1], live.lat, live.lng)
            if walk <= max_walk:
                pickups.append((sid, st, o, walk))
        dropoffs = [
            (sid, st, off.get(sid, 0)) for sid, st in states.items()
            if st.proj is not None and sid not in picks and st.live.can_dropoff and st.decision.label == WILL_RUN_OUT
            and st.live.docks - off.get(sid, 0) >= 1 and off.get(sid, 0) + 1 <= MAX_K
        ]
        for sid_p, sp, op, walk in pickups:
            c_p, c_p2 = _cost(sp.proj, op), _cost(sp.proj, op - 1)
            if c_p is None or c_p2 is None:
                continue
            for sid_t, stt, ot in dropoffs:
                c_t, c_t2 = _cost(stt.proj, ot), _cost(stt.proj, ot + 1)
                if c_t is None or c_t2 is None:
                    continue
                value = (c_p + c_t) - (c_p2 + c_t2)
                if value < pl.min_value:
                    continue
                ride = haversine_km(sp.live.lat, sp.live.lng, stt.live.lat, stt.live.lng)
                minutes = move_minutes(walk, ride)
                score = value / minutes
                if best is None or score > best.score:
                    best = DayMove(sid_p, sid_t, walk, ride, minutes, value, score)
        if best is None:
            break
        plan.append(best)
        off[best.pickup] = off.get(best.pickup, 0) - 1
        off[best.dropoff] = off.get(best.dropoff, 0) + 1
        picks.add(best.pickup)
        drops.add(best.dropoff)
        t = states[best.dropoff].live
        pos = (t.lat, t.lng)
    return plan


def evaluate_moves(states: dict, plan: list) -> float:
    """Total expected missed trips avoided if these moves were made in order (for comparing planners)."""
    off: dict[str, int] = {}
    total = 0.0
    for m in plan:
        ps, ts = states[m.pickup], states[m.dropoff]
        if ps.proj is None or ts.proj is None:
            continue
        op, ot = off.get(m.pickup, 0), off.get(m.dropoff, 0)
        a, b, c, d = _cost(ps.proj, op), _cost(ps.proj, op - 1), _cost(ts.proj, ot), _cost(ts.proj, ot + 1)
        if None not in (a, b, c, d):
            total += (a + c) - (b + d)
        off[m.pickup], off[m.dropoff] = op - 1, ot + 1
    return total


def day_steps(plan: list[DayMove], states: dict) -> list[Step]:
    """Walk + ride steps. `*_need_before`: + = bikes that can be taken, - = bikes needed."""
    steps: list[Step] = []
    prev: str | None = None
    taken: dict[str, int] = {}
    given: dict[str, int] = {}
    for m in plan:
        p, t = states[m.pickup], states[m.dropoff]
        spare = max(p.decision.spare_bikes, p.decision.docks_to_free) - taken.get(m.pickup, 0)
        need = -(t.decision.needed_bikes - given.get(m.dropoff, 0))
        steps.append(Step("walk", prev, m.pickup, m.walk_km, 60 * m.walk_km / cfg().planner.walk_kmh, 0,
                          None, spare))
        steps.append(Step("ride", m.pickup, m.dropoff, m.ride_km, 60 * m.ride_km / cfg().planner.ride_kmh + cfg().planner.overhead_min,
                          1, spare, need))
        taken[m.pickup] = taken.get(m.pickup, 0) + 1
        given[m.dropoff] = given.get(m.dropoff, 0) + 1
        prev = m.dropoff
    return steps
