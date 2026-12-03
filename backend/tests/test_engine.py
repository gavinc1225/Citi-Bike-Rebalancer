"""Phases 5-7: whole-day projection, decisions, planner, and the consistency invariants."""

from __future__ import annotations

import random
from datetime import datetime, timedelta

import numpy as np
import pytest

from app import clock, config, dayplanner, decide, engine, history, invariants
from app.pace import Pace
from app.projection import K0, StationInput, simulate
from tests.helpers import GROVE, WED_315, live_clock_at, random_fixture, snapshot_at

IDS = history.load().ids
TOL = config.cfg().planner.pickup_harm_tolerance


def grove_state(hist, when=WED_315, pace=1.0):
    """The Dec 2 screenshot station: 21 bikes, 7 free docks, 42 docks, 14 out of service, plus 11 healthy neighbours."""
    ids = ["JC115"] + [i for i in IDS if i != "JC115"][:11]
    snap = snapshot_at(when, ids, capacity={"JC115": 42}, overrides={"JC115": dict(GROVE)})
    return engine.evaluate(snap, hist, live_clock_at(when), Pace(pace), use_cache=False)


# ---------------------------------------------------------------- Phase 5: projection
def test_grove_projection_is_never_negative_and_empties_in_the_late_afternoon(sept_history):
    res = grove_state(sept_history)  # September rates, pace 1.0, Wed 3:16 pm
    p = res.states["JC115"].proj
    assert p.mean.min() >= 0 and p.p10.min() >= 0 and p.p90.max() <= p.usable
    assert p.usable == 28 and p.times[0] == clock.to_ny(WED_315)
    assert p.empty_time is not None
    assert clock.to_ny(datetime(2026, 12, 2, 16, 45)) <= p.empty_time <= clock.to_ny(datetime(2026, 12, 2, 17, 45)), p.empty_time


def test_projection_properties_on_random_stations(oct_history):
    """Every projected value stays in [0, usable]; the card's numbers reconcile; tables move the right way."""
    rng = random.Random(7)
    inputs = []
    for sid in rng.sample(IDS, 40):
        u = rng.randint(6, 60)
        d, a = oct_history.rates(sid, "weekday")
        inputs.append(StationInput(sid, rng.randint(0, u), u, d, a))
    as_of = clock.to_ny(datetime(2026, 12, 2, rng.randint(0, 23), rng.randint(0, 59), rng.randint(0, 59)))
    out = simulate(inputs, as_of, rng.uniform(0.3, 1.5))
    for s in inputs:
        p = out[s.sid]
        for arr in (p.mean, p.p10, p.p90):
            assert arr.min() >= -1e-6 and arr.max() <= s.usable + 1e-6
        end = s.bikes + p.expected_arrivals - p.missed_returns - p.expected_departures + p.missed_pickups
        assert abs(end - p.expected_end) < 0.05
        ok = p.valid
        assert np.all(np.diff(p.mp_table[ok]) <= 1e-4)  # more starting bikes never means more missed pickups
        assert np.all(np.diff(p.mr_table[ok]) >= -1e-4)  # and never fewer missed returns
        assert p.times[0] == as_of and all(b >= a for a, b in zip(p.times, p.times[1:]))


def test_busier_day_means_more_missed_pickups(oct_history):
    low = grove_state(oct_history, pace=0.3).states["JC115"].proj
    high = grove_state(oct_history, pace=1.5).states["JC115"].proj
    assert high.missed_pickups > low.missed_pickups


# ---------------------------------------------------------------- Phase 6: decisions
def test_blocked_station_is_left_alone():
    snap = snapshot_at(WED_315, IDS[:6], overrides={IDS[0]: {"last_reported": int(clock.to_ny(WED_315).timestamp()) - 3600}})
    res = engine.evaluate(snap, history.load(), live_clock_at(WED_315), Pace(), use_cache=False)
    s = res.states[IDS[0]]
    assert s.decision.label == decide.LEAVE_ALONE and s.proj is None and "Skipped" in s.decision.reason


def test_labels_cover_run_out_fill_up_and_spare(oct_history):
    when = datetime(2026, 12, 2, 7, 30)
    ids = IDS[:60]
    over = {i: dict(num_bikes_available=1, num_docks_available=29) for i in ids[:20]}  # nearly empty
    over.update({i: dict(num_bikes_available=29, num_docks_available=1) for i in ids[20:40]})  # nearly full
    res = engine.evaluate(snapshot_at(when, ids, overrides=over), oct_history, live_clock_at(when), Pace(), use_cache=False)
    labels = {s.decision.label for s in res.states.values()}
    assert {decide.WILL_RUN_OUT, decide.WILL_FILL_UP} <= labels
    for s in res.states.values():
        d = s.decision
        if d.label == decide.WILL_RUN_OUT:
            assert d.needed_bikes >= 1 and d.needed_bikes <= s.live.docks
        if d.label == decide.WILL_FILL_UP:
            assert d.docks_to_free >= 1 and d.docks_to_free <= s.live.bikes
        if d.label == decide.HAS_SPARE:
            assert 1 <= d.spare_bikes <= s.live.bikes


# ---------------------------------------------------------------- Phase 6: planner properties
def _plan_checks(res, start):
    states = res.states
    moves = dayplanner.plan_day(states, start)
    off: dict[str, int] = {}
    picks, drops = set(), set()
    for m in moves:
        ps, ts = states[m.pickup], states[m.dropoff]
        assert ps.live.can_pickup and ts.live.can_dropoff and not ps.live.blocked and not ts.live.blocked
        assert m.value >= config.cfg().planner.min_value and m.walk_km <= config.cfg().planner.max_walk_km + 1e-9
        off[m.pickup] = off.get(m.pickup, 0) - 1
        off[m.dropoff] = off.get(m.dropoff, 0) + 1
        picks.add(m.pickup)
        drops.add(m.dropoff)
        # a bike is never taken from a station whose own day gets worse (beyond simulation noise)
        k = K0 + off[m.pickup]
        assert ps.proj.mp_table[k] - ps.proj.mp_table[K0] <= TOL + 1e-9
        assert ps.live.bikes + off[m.pickup] >= 0 and ts.live.docks - off[m.dropoff] >= 0
    assert not (picks & drops)
    return moves


def test_planner_properties_on_random_fixtures(oct_history):
    rng = random.Random(11)
    n_moves = 0
    for _ in range(12):
        ids, over, caps = random_fixture(rng, IDS, 14)
        when = datetime(2026, 12, 2, rng.choice([6, 7, 8, 12, 16, 17, 18, 20]), rng.randint(0, 59))
        res = engine.evaluate(snapshot_at(when, ids, overrides=over, capacity=caps), oct_history, live_clock_at(when), Pace(), use_cache=False)
        some = res.states[ids[0]].live
        n_moves += len(_plan_checks(res, (some.lat, some.lng)))
    assert n_moves > 0  # the properties above were exercised on real plans


def test_a_morning_pickup_at_grove_never_makes_its_evening_worse(sept_history):
    """Replay-style check at Tue Sept 29, 7:00 am (September history, assumed 15-bike start)."""
    when = datetime(2026, 9, 29, 7, 0)
    ids = ["JC115"] + [i for i in IDS if i != "JC115"][:11]
    over = {"JC115": dict(num_bikes_available=15, num_docks_available=27, num_bikes_disabled=0, num_docks_disabled=0)}
    res = engine.evaluate(snapshot_at(when, ids, capacity={"JC115": 42}, overrides=over), sept_history, live_clock_at(when), Pace(), use_cache=False)
    g = res.states["JC115"].proj
    moves = _plan_checks(res, (res.states["JC115"].live.lat, res.states["JC115"].live.lng))
    taken = sum(1 for m in moves if m.pickup == "JC115")
    assert g.mp_table[K0 - taken] - g.mp_table[K0] <= TOL + 1e-9
    # At 7 am Grove refills within hours (+76 bikes on a typical weekday morning), so a morning pickup is harmless.
    # The rule is not vacuous: at 3:16 pm taking 10 bikes really does make the evening worse.
    pm = grove_state(sept_history).states["JC115"].proj
    assert pm.mp_table[K0 - 10] > pm.mp_table[K0] + TOL


def test_no_moves_needed_late_at_night(oct_history):
    when = datetime(2026, 12, 2, 23, 50)
    res = engine.evaluate(snapshot_at(when, IDS[:20], bikes=15), oct_history, live_clock_at(when), Pace(), use_cache=False)
    assert dayplanner.plan_day(res.states, (40.72, -74.04)) == []


# ---------------------------------------------------------------- Phase 7: invariants
def _state_response(res):
    return {"as_of": res.clock.iso, "stations": [engine.summary(res, sid) | ({"series": engine.detail(res, sid)["series"]} if res.states[sid].proj else {}) for sid in res.states]}


def test_invariants_hold_on_50_random_live_fixtures_and_the_grove_fixture(oct_history):
    rng = random.Random(2026)
    fixtures = []
    for _ in range(50):
        ids, over, caps = random_fixture(rng, IDS, 12)
        day = rng.choice([datetime(2026, 12, 2), datetime(2026, 12, 5), datetime(2026, 12, 25)])  # weekday, Saturday, holiday
        fixtures.append((day.replace(hour=rng.randint(0, 23), minute=rng.randint(0, 59), second=rng.randint(0, 59)), ids, over, caps))
    for when, ids, over, caps in fixtures:
        snap = snapshot_at(when, ids, overrides=over, capacity=caps)
        res = engine.evaluate(snap, oct_history, live_clock_at(when), Pace(), use_cache=False)
        resp = _state_response(res)
        assert invariants.check_state(resp) == [], (when, invariants.check_state(resp))
        s0 = res.states[ids[0]].live
        steps = dayplanner.day_steps(dayplanner.plan_day(res.states, (s0.lat, s0.lng)), res.states)
        plan = {"as_of": res.clock.iso, "steps": [s.to_dict() for s in steps]}
        assert invariants.check_plan(plan, {s["id"]: s for s in resp["stations"]}) == []
    res = grove_state(oct_history)
    assert invariants.check_state(_state_response(res)) == []


def test_original_grove_screenshot_bugs_are_gone(oct_history):
    """Wed Dec 2, 3:16 pm: the chart marker said 7 am, projected -50 bikes, 14 docks were unexplained, September pace."""
    res = grove_state(oct_history)
    d = engine.detail(res, "JC115")
    assert d["as_of_label"] == "Wed 3:16 pm" and d["series"]["times"][0] == d["as_of"]  # 1. one clock, not 7 am
    assert min(d["series"]["mean"] + d["series"]["p10"]) >= 0 and d["projection"]["expected_end"] >= 0  # 2. never negative
    assert d["now"]["out_of_service"] == 14 and d["now"]["unaccounted"] == 0 and d["now"]["capacity"] == 42  # 3. docks add up
    assert d["forecast_source"] == "Oct 2026 weekdays" and d["pace"]["source"] in ("typical", "live")  # 4. newest month named
    assert d["now"]["bikes"] + d["now"]["docks_free"] + d["now"]["out_of_service"] == 42


def test_invariant_violations_raise_in_dev_and_quarantine_in_production(oct_history, monkeypatch):
    res = grove_state(oct_history)
    resp = _state_response(res)
    bad = resp["stations"][0]
    bad["series"]["mean"][3] = -50  # the original screenshot bug
    with pytest.raises(invariants.InvariantViolation):
        invariants.enforce_state(resp)
    monkeypatch.setenv("REBALANCER_ENV", "production")
    out = invariants.enforce_state(resp)
    quarantined = next(s for s in out["stations"] if s["id"] == bad["id"])
    assert quarantined["label"] == "Leave alone" and any(c["code"] == "INVARIANT" for c in quarantined["checks"])


def test_blocked_stations_never_appear_in_a_plan(oct_history):
    ids = IDS[:14]
    over = {i: {"is_installed": 0} for i in ids[:5]}  # five stations blocked outright (not installed)
    when = datetime(2026, 12, 2, 7, 30)
    res = engine.evaluate(snapshot_at(when, ids, overrides=over), oct_history, live_clock_at(when), Pace(), use_cache=False)
    s0 = res.states[ids[-1]].live
    moves = dayplanner.plan_day(res.states, (s0.lat, s0.lng))
    used = {m.pickup for m in moves} | {m.dropoff for m in moves}
    assert not used & set(ids[:5])
