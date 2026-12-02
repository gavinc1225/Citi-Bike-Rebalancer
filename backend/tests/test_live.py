"""Live GBFS mode, tested offline against a fake feed (no network).

Covers: happy path, stale feed, unreachable feed, per-station exclusions, inventory limits on need,
and that plan logs never contain the rider's coordinates.
"""

from __future__ import annotations

import random
import time

import pytest
from fastapi.testclient import TestClient

from app import live
from app.data import load
from app.forecast import live_need
from app.main import app

START = {"lat": 40.7196, "lng": -74.0431}  # near Grove St PATH


class FakeFeed:
    """Stands in for live.fetch_json. Per-station overrides replace the healthy default."""

    def __init__(self, age_s: float = 60, bikes: int = 15, capacity: int = 30):
        self.age_s, self.bikes, self.capacity = age_s, bikes, capacity
        self.overrides: dict[str, dict] = {}
        self.fail = False

    def __call__(self, url: str) -> dict:
        if self.fail:
            raise OSError("network down")
        now = int(time.time())
        ids = load().ids
        if url == live.INFO_URL:
            stations = [
                {"station_id": f"uuid-{sid}", "short_name": sid, "capacity": self.capacity} for sid in ids
            ] + [{"station_id": "uuid-nyc", "short_name": "6140.05", "capacity": 50}]  # a Manhattan station
            return {"data": {"stations": stations}}
        stations = []
        for sid in ids:
            raw = {
                "station_id": f"uuid-{sid}", "is_installed": 1, "is_renting": 1, "is_returning": 1,
                "num_bikes_available": self.bikes, "num_ebikes_available": 0,
                "num_docks_available": self.capacity - self.bikes, "num_bikes_disabled": 0,
                "last_reported": now - 60,
            }
            raw.update(self.overrides.get(sid, {}))
            stations.append(raw)
        stations.append({"station_id": "uuid-nyc", "is_installed": 1, "is_renting": 1, "is_returning": 1,
                         "num_bikes_available": 10, "num_docks_available": 40, "last_reported": now - 60})
        return {"last_updated": now - int(self.age_s), "data": {"stations": stations}}


@pytest.fixture()
def feed(monkeypatch):
    f = FakeFeed()
    live.reset_cache()
    monkeypatch.setattr(live, "fetch_json", f)
    yield f
    live.reset_cache()


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def test_live_state_happy_path(feed, client):
    body = client.get("/api/live/state", params={"window": 3}).json()
    assert body["source"] == "live" and len(body["stations"]) == 108
    assert body["excluded_stations"] == 0
    assert [s["id"] for s in body["sources_used"]] == ["G1", "G2"]
    assert body["sources_restricted"][0]["id"] == "S1"  # Sept data only as a labelled prior
    assert all(s["capacity"] == 30 and s["bikes"] == 15 for s in body["stations"])


def test_stale_feed_is_refused_with_reason(feed, client):
    feed.age_s = 900
    r = client.get("/api/live/state")
    assert r.status_code == 503 and "stale" in r.json()["detail"] and "Replay" in r.json()["detail"]
    r = client.post("/api/plan", json={**START, "source": "live"})
    assert r.status_code == 503 and r.json()["detail"].startswith("Live data unavailable")


def test_unreachable_feed_is_refused(feed, client):
    feed.fail = True
    r = client.post("/api/plan", json={**START, "source": "live"})
    assert r.status_code == 503 and "could not reach" in r.json()["detail"]


def test_replay_still_works_when_live_is_down(feed, client):
    feed.fail = True
    r = client.post("/api/plan", json={**START, "source": "replay"})
    assert r.status_code == 200 and r.json()["source"] == "replay"


def test_out_of_service_station_is_never_planned(feed, client):
    ids = load().ids
    broken = ids[: len(ids) // 2]  # half the system is not renting
    for sid in broken:
        feed.overrides[sid] = {"is_renting": 0}
    body = client.get("/api/live/state").json()
    rows = {s["id"]: s for s in body["stations"]}
    assert all(not rows[sid]["usable"] and rows[sid]["need"] == 0 for sid in broken)
    assert body["excluded_stations"] == len(broken)
    plan = client.post("/api/plan", json={**START, "source": "live", "moves": 40}).json()
    visited = {s["to"] for s in plan["steps"]}
    assert not visited & set(broken)


def test_whole_feed_unusable_is_refused(feed, client):
    for sid in load().ids:
        feed.overrides[sid] = {"is_installed": 0}
    assert client.get("/api/live/state").status_code == 503


def test_missing_last_reported_excludes_station(feed, client):
    feed.overrides["JC115"] = {"last_reported": 0}
    rows = {s["id"]: s for s in client.get("/api/live/state").json()["stations"]}
    assert not rows["JC115"]["usable"] and "last_reported" in rows["JC115"]["excluded_reason"]


def test_live_need_never_exceeds_inventory():
    rng = random.Random(4150)
    for _ in range(5000):
        cap = rng.randint(1, 60)
        bikes = rng.randint(0, cap)
        docks = cap - bikes
        need = live_need(bikes, docks, cap, rng.uniform(-80, 80))
        assert need <= bikes and -need <= docks


def test_live_plan_respects_bikes_present(feed, client):
    """A station near the start holds only 4 bikes: a plan can take at most 4 from it, whatever the forecast says."""
    feed.bikes = 15
    feed.overrides["JC115"] = {"num_bikes_available": 4, "num_docks_available": 26}
    plan = client.post("/api/plan", json={**START, "source": "live", "moves": 40, "max_walk_km": 2}).json()
    taken = sum(1 for s in plan["steps"] if s["kind"] == "ride" and s["from"] == "JC115")
    assert taken <= 4


def test_plan_logs_contain_no_coordinates(feed, client, capsys):
    client.post("/api/plan", json={**START, "source": "live"})
    client.post("/api/plan", json={**START, "source": "replay"})
    out = capsys.readouterr().out
    assert '"event":"rebalancer"' in out
    assert str(START["lat"]) not in out and str(START["lng"]) not in out and "40.71" not in out
