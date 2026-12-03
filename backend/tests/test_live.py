"""Live mode through the API, against a fake feed (no network): state, station card, audit, plan, refusals, logs."""

from __future__ import annotations

from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app import clock, engine, history, live, store
from app.main import app
from tests.helpers import GROVE, WED_315, FakeFeed

IDS = history.load().ids
FEED_IDS = IDS[:24]  # the other stations are missing from the fake feed (MISSING_LIVE)
START = {"lat": 40.72, "lng": -74.04}


@pytest.fixture()
def feed(monkeypatch, tmp_path):
    f = FakeFeed(FEED_IDS, bikes=15, capacity=30)
    live.reset_cache()
    engine.clear_cache()
    monkeypatch.setattr(live, "fetch_json", f)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "no-recordings.sqlite")  # no collector on this "server"
    yield f
    live.reset_cache()
    engine.clear_cache()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_state_has_one_clock_pace_and_source(feed, client):
    with clock.freeze(WED_315):
        b = client.get("/api/live/state").json()
    assert b["as_of"] == "2026-12-02T15:16:00-05:00" and b["as_of_label"] == "Wed 3:16 pm"
    assert b["forecast_source"] == "Oct 2026 weekdays" and b["day_type"] == "weekday"
    assert b["pace"]["source"] == "typical" and b["pace"]["value"] == 1.0  # no recordings here: says so
    assert len(b["stations"]) == 108 and sum(b["counts"].values()) == 108
    assert [s["id"] for s in b["sources_used"]] == ["G1", "G2"] and b["sources_restricted"][0]["id"] == "S1"
    assert "Oct 2026" in b["sources_restricted"][0]["title"]


def test_station_card_reconciles_and_names_its_checks(feed, client):
    feed.overrides["JC115"] = dict(GROVE)
    feed.caps["JC115"] = 42
    feed.ids = ["JC115"] + [i for i in FEED_IDS if i != "JC115"]
    with clock.freeze(WED_315):
        d = client.get("/api/live/station/JC115").json()
    n = d["now"]
    assert (n["bikes"], n["docks_free"], n["out_of_service"], n["unaccounted"], n["capacity"]) == (21, 7, 14, 0, 42)
    assert n["bikes"] + n["docks_free"] + n["out_of_service"] + n["unaccounted"] == n["capacity"]
    assert d["series"]["times"][0] == d["as_of"] and d["series"]["empty_line"] == 0 and d["series"]["full_line"] == n["usable_slots"]
    assert d["chip"] and d["reason"] and d["forecast_source"] == "Oct 2026 weekdays"
    assert client.get("/api/live/station/NOPE").status_code == 404


def test_stale_feed_is_refused_with_reason(feed, client):
    feed.age_s = 900
    r = client.get("/api/live/state")
    assert r.status_code == 503 and "stale" in r.json()["detail"] and "Replay" in r.json()["detail"]
    r = client.post("/api/plan", json={**START, "source": "live"})
    assert r.status_code == 503 and r.json()["detail"].startswith("Live data unavailable")


def test_unreachable_feed_is_refused_and_replay_still_works(feed, client):
    feed.fail = True
    assert client.post("/api/plan", json={**START, "source": "live"}).status_code == 503
    assert client.post("/api/plan", json={**START, "source": "replay"}).status_code == 200


def test_stations_that_are_not_reporting_are_left_alone_and_never_planned(feed, client):
    broken = FEED_IDS[: len(FEED_IDS) // 2]
    for sid in broken:
        feed.overrides[sid] = {"is_installed": 0}
    with clock.freeze(datetime(2026, 12, 2, 7, 30)):
        state = client.get("/api/live/state").json()
        plan = client.post("/api/plan", json={**START, "source": "live", "moves": 40}).json()
    rows = {s["id"]: s for s in state["stations"]}
    assert all(rows[s]["label"] == "Leave alone" and any(c["code"] == "NOT_INSTALLED" for c in rows[s]["checks"]) for s in broken)
    assert not {x["to"] for x in plan["steps"]} & set(broken)


def test_whole_feed_unusable_is_refused(feed, client):
    for sid in FEED_IDS:
        feed.overrides[sid] = {"is_installed": 0}
    assert client.get("/api/live/state").status_code == 503


def test_audit_endpoint_counts_checks(feed, client):
    feed.overrides[FEED_IDS[0]] = {"is_renting": False}
    feed.overrides[FEED_IDS[1]] = dict(num_bikes_available=10, num_docks_available=10)
    b = client.get("/api/audit").json()
    assert b["counts"]["NOT_RENTING"] == 1 and b["counts"]["UNACCOUNTED_DOCKS"] == 1 and b["counts"]["MISSING_LIVE"] == 108 - len(FEED_IDS)
    assert {s["id"] for s in b["stations"]} >= {FEED_IDS[0], FEED_IDS[1]}


def test_live_plan_never_takes_more_bikes_than_a_station_has(feed, client):
    feed.overrides[FEED_IDS[0]] = dict(num_bikes_available=2, num_docks_available=28)
    with clock.freeze(datetime(2026, 12, 2, 7, 30)):
        plan = client.post("/api/plan", json={**START, "source": "live", "moves": 40, "max_walk_km": 3}).json()
    taken = sum(1 for s in plan["steps"] if s["kind"] == "ride" and s["from"] == FEED_IDS[0])
    assert taken <= 2
    assert plan["as_of"] == "2026-12-02T07:30:00-05:00" and plan["totals"]["missed_trips_avoided"] >= 0
    assert plan["comparison"]["name"] == "nearest-first"


def test_no_moves_needed_says_so(feed, client):
    with clock.freeze(datetime(2026, 12, 2, 23, 50)):
        plan = client.post("/api/plan", json={**START, "source": "live"}).json()
    assert plan["steps"] == [] and plan["empty_reason"].startswith("No moves needed")


def test_van_mode_is_not_offered_with_live_data(feed, client):
    assert client.post("/api/plan", json={**START, "source": "live", "mode": "van"}).status_code == 422


def test_plan_logs_contain_no_coordinates(feed, client, capsys):
    with clock.freeze(WED_315):
        client.post("/api/plan", json={**START, "source": "live"})
        client.post("/api/plan", json={**START, "source": "replay"})
    out = capsys.readouterr().out
    assert '"event":"rebalancer"' in out and '"pace_source"' in out
    assert str(START["lat"]) not in out and str(START["lng"]) not in out and "40.72" not in out


def test_system_endpoint_prints_the_engine_config_and_history(feed, client):
    with clock.freeze(WED_315):
        e = client.get("/api/system").json()["engine"]
    assert e["config"]["simulation"] == {"runs": 200, "seed": 0, "step_minutes": 15, "substeps": 3}
    assert e["config"]["pace"]["clip_max"] == 1.5 and e["config"]["audit"]["stale_minutes"] == 10
    assert e["history"]["month"] == "2026-10" and e["pace"]["label"].startswith("Typical Oct 2026")
