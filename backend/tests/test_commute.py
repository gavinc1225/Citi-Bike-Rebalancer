"""Commute mode: moves that stay on the rider's way from A to B, within an extra-minutes budget. No network."""

from __future__ import annotations

import random
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import clock, config, dayplanner, engine, history, invariants, live, store
from app.main import app
from app.pace import Pace
from tests.helpers import FakeFeed, live_clock_at, random_fixture, snapshot_at

IDS = history.load().ids
FEED_IDS = IDS[:24]
A, B = {"lat": 40.72, "lng": -74.04}, {"end_lat": 40.73, "end_lng": -74.03}


def _fixture(oct_history, seed):
    rng = random.Random(seed)
    ids, over, caps = random_fixture(rng, IDS, 16)
    when = datetime(2026, 12, 2, rng.choice([6, 7, 8, 16, 17, 18]), rng.randint(0, 59))
    return engine.evaluate(snapshot_at(when, ids, overrides=over, capacity=caps), oct_history, live_clock_at(when), Pace(), use_cache=False), ids


def _check(res, moves, baseline, trip, extra):
    states = res.states
    picks, drops = set(), set()
    for m in moves:
        assert states[m.pickup].live.can_pickup and states[m.dropoff].live.can_dropoff
        assert not states[m.pickup].live.blocked and not states[m.dropoff].live.blocked
        assert m.value >= config.cfg().planner.min_value
        picks.add(m.pickup)
        drops.add(m.dropoff)
    assert not (picks & drops)
    assert len(moves) <= config.cfg().planner.commute_moves
    if moves:
        assert trip <= baseline + extra + 1e-6  # never more than the extra time the rider accepted


def test_commute_properties_on_random_fixtures(oct_history):
    n = 0
    for seed in range(14):
        res, ids = _fixture(oct_history, seed)
        a, b = res.states[ids[0]].live, res.states[ids[1]].live
        for extra in (0, 5, 15):
            moves, baseline, trip = dayplanner.plan_commute(res.states, (a.lat, a.lng), (b.lat, b.lng), extra, max_walk_km=3)
            _check(res, moves, baseline, trip, extra)
            n += len(moves)
    assert n > 0  # exercised on real plans, not vacuously


def test_a_pair_the_day_planner_chooses_is_found_when_it_is_on_the_way(oct_history):
    for seed in range(30):
        res, ids = _fixture(oct_history, seed)
        s0 = res.states[ids[0]].live
        day = dayplanner.plan_day(res.states, (s0.lat, s0.lng), 1)
        if not day:
            continue
        p, d = res.states[day[0].pickup].live, res.states[day[0].dropoff].live
        moves, baseline, trip = dayplanner.plan_commute(res.states, (p.lat, p.lng), (d.lat, d.lng), 15, max_walk_km=3)
        assert moves and moves[0].value > 0
        _check(res, moves, baseline, trip, 15)
        return
    pytest.fail("no fixture produced a day plan to commute along")


def test_destination_step_passes_the_plan_invariants(oct_history):
    for seed in range(30):
        res, ids = _fixture(oct_history, seed)
        a, b = res.states[ids[0]].live, res.states[ids[1]].live
        moves, *_ = dayplanner.plan_commute(res.states, (a.lat, a.lng), (b.lat, b.lng), 15, max_walk_km=3)
        if moves:
            steps = dayplanner.day_steps(moves, res.states) + [dayplanner.finish_walk(moves, res.states, (b.lat, b.lng))]
            summaries = {sid: engine.summary(res, sid) for sid in res.states}
            resp = {"as_of": "x", "steps": [s.to_dict() for s in steps]}
            assert invariants.check_plan(resp, summaries) == []
            assert steps[-1].to == "destination"
            return
    pytest.fail("no commute plan was produced")


# ---------------------------------------------------------------- API
@pytest.fixture()
def feed(monkeypatch, tmp_path):
    f = FakeFeed(FEED_IDS, bikes=15, capacity=30)
    live.reset_cache()
    engine.clear_cache()
    monkeypatch.setattr(live, "fetch_json", f)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "no-recordings.sqlite")
    yield f
    live.reset_cache()
    engine.clear_cache()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_commute_needs_live_data_and_a_destination_in_the_service_area(feed, client):
    body = {**A, **B, "mode": "commute", "source": "live"}
    assert client.post("/api/plan", json={**body, "source": "replay"}).status_code == 422
    assert client.post("/api/plan", json={**A, "mode": "commute", "source": "live"}).status_code == 422
    assert client.post("/api/plan", json={**body, "end_lat": 40.70, "end_lng": -74.01}).status_code == 422  # across the river


def test_commute_with_the_same_start_and_destination_is_refused_with_a_clear_message(feed, client):
    r = client.post("/api/plan", json={**A, "end_lat": A["lat"], "end_lng": A["lng"], "mode": "commute", "source": "live"})
    assert r.status_code == 422 and "same place" in r.json()["detail"]


def test_commute_response_is_consistent(feed, client):
    # make the first half of the fake feed nearly full and the second half nearly empty so moves exist
    for i, sid in enumerate(FEED_IDS):
        full = i % 2 == 0
        feed.overrides[sid] = dict(num_bikes_available=28 if full else 1, num_docks_available=2 if full else 29)
    with clock.freeze(datetime(2026, 12, 2, 7, 30)):
        r = client.post("/api/plan", json={**A, **B, "mode": "commute", "source": "live", "extra_min": 15, "max_walk_km": 5})
    assert r.status_code == 200
    plan = r.json()
    t = plan["totals"]
    assert plan["mode"] == "commute" and plan["comparison"] is None and plan["end"] == {"lat": B["end_lat"], "lng": B["end_lng"]}
    assert t["extra_minutes"] >= 0 and t["trip_minutes"] <= t["baseline_minutes"] + 15 + 1e-6
    if plan["steps"]:
        assert plan["steps"][-1]["to"] == "destination" and plan["steps"][-1]["kind"] == "walk"
    else:
        assert plan["empty_reason"]
