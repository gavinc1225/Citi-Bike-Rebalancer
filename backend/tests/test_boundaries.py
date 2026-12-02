"""E6 system boundaries: what the system must refuse, restrict, or flag. Each test names the boundary."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app

START = {"lat": 40.7196, "lng": -74.0431}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


# ---- refusal: requests outside the service area or time range
@pytest.mark.parametrize("lat,lng", [(41.5, -74.04), (40.2, -74.04), (40.72, -73.5), (40.72, -75.0)])
def test_start_point_outside_service_area_is_refused(client, lat, lng):
    assert client.post("/api/plan", json={"lat": lat, "lng": lng}).status_code == 422


@pytest.mark.parametrize("at", ["2026-08-31T23:00", "2026-10-01T00:00", "2027-01-01T07:00"])
def test_replay_outside_september_is_refused(client, at):
    assert client.post("/api/plan", json={**START, "at": at}).status_code == 422
    assert client.get("/api/state", params={"at": at}).status_code == 422


@pytest.mark.parametrize("field,value", [("window", 13), ("window", 0), ("moves", 41), ("max_walk_km", 6), ("van_capacity", 61)])
def test_request_limits_are_enforced(client, field, value):
    assert client.post("/api/plan", json={**START, field: value}).status_code == 422


# ---- refusal: no LLM
def test_explain_is_disabled_by_design(client):
    r = client.post("/api/explain")
    assert r.status_code == 501 and "LLM" in r.json()["detail"]


# ---- location search: out-of-area and low-confidence queries
@pytest.mark.parametrize("q", ["times square", "washington st brooklyn", "grove street newark", "penn station"])
def test_out_of_area_search_is_refused(client, q):
    body = client.get("/api/geocode", params={"q": q}).json()
    assert body["results"] == [] and body["confident"] is False and "outside" in body["note"]


@pytest.mark.parametrize("q", ["asdfghjkl", "pizza", "xyz"])
def test_nonsense_search_is_never_confident(client, q):
    body = client.get("/api/geocode", params={"q": q}).json()
    assert body["confident"] is False


def test_landmark_alias_is_confident(client):
    body = client.get("/api/geocode", params={"q": "hoboken terminal"}).json()
    assert body["confident"] is True and body["results"][0]["id"] in ("HB107", "HB101")


def test_city_word_prefers_that_city(client):
    body = client.get("/api/geocode", params={"q": "city hall hoboken"}).json()
    assert body["results"][0]["id"] == "HB105"


# ---- flag: plans that were weak in evaluation carry a reliability level
@pytest.mark.parametrize(
    "at,level",
    [("2026-09-29T07:00", "higher"), ("2026-09-29T17:00", "medium"), ("2026-09-29T12:00", "low"),
     ("2026-09-26T10:00", "low"), ("2026-09-07T08:00", "low")],  # Sept 7 is Labor Day
)
def test_plan_reliability_level(client, at, level):
    body = client.post("/api/plan", json={**START, "at": at}).json()
    assert body["reliability"]["level"] == level and body["reliability"]["note"]


# ---- logging/documenting: every plan response says which sources it used
def test_replay_plan_lists_its_sources(client):
    body = client.post("/api/plan", json=START).json()
    assert [s["id"] for s in body["sources_used"]] == ["S1"] and body["sources_excluded"] == []


# ---- empty plans explain themselves instead of returning a bad route
def test_fringe_start_gets_an_explained_empty_plan(client):
    body = client.post("/api/plan", json={"lat": 40.80, "lng": -74.15, "max_walk_km": 0.5}).json()
    assert body["steps"] == [] and body["empty_reason"]
