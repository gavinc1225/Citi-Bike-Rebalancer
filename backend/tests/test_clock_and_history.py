"""Phase 1 (one clock) and Phase 2 (newest month -> history profiles)."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app import clock, config, live
from app.main import app
from pipeline import trips_source
from tests.helpers import GROVE, WED_315, FakeFeed

from app import history as history_mod

IDS = history_mod.load().ids


# ---------------------------------------------------------------- Phase 1: one clock
@pytest.fixture()
def client(monkeypatch):
    feed = FakeFeed(IDS)
    feed.overrides["JC115"] = dict(GROVE)
    live.reset_cache()
    monkeypatch.setattr(live, "fetch_json", feed)
    with TestClient(app) as c:
        yield c
    live.reset_cache()


def test_live_card_uses_one_time_everywhere(client):
    """Wed Dec 2, 2026 15:16: as_of, the label, the chart start and the forecast window all say 15:16."""
    with clock.freeze(WED_315):
        d = client.get("/api/live/station/JC115").json()
        s = client.get("/api/live/state").json()
    assert d["as_of"] == "2026-12-02T15:16:00-05:00" and s["as_of"] == d["as_of"]
    assert d["as_of_label"] == "Wed 3:16 pm" and s["as_of_label"] == "Wed 3:16 pm"
    assert d["series"]["times"][0] == d["as_of"]  # the chart's "now" marker and the forecast window start
    assert all(datetime.fromisoformat(t) >= datetime.fromisoformat(d["as_of"]) for t in d["series"]["times"])
    assert d["forecast_source"] == "Oct 2026 weekdays"  # not September's pace/history in December


def test_replay_card_uses_the_selected_time(client):
    r = client.get("/api/state", params={"at": "2026-09-29T07:00", "window": 3}).json()
    assert r["mode"] == "replay" and r["as_of"] == "2026-09-29T07:00:00-04:00" and r["as_of_label"] == "Tue 7:00 am"
    p = client.post("/api/plan", json={"lat": 40.7196, "lng": -74.0431, "at": "2026-09-29T07:00"}).json()
    assert p["as_of"] == r["as_of"] and p["source"] == "replay"


def test_clock_modes():
    with clock.freeze(WED_315):
        c = clock.live_clock()
    assert c.mode == "live" and c.label == "Wed 3:16 pm" and c.minute_of_day == 15 * 60 + 16
    assert clock.replay_clock(datetime(2026, 9, 29, 7)).mode == "replay"


def test_day_type_calendar():
    assert config.day_type(datetime(2026, 11, 26).date()) == "offday"  # Thanksgiving
    assert config.day_type(datetime(2026, 11, 27).date()) == "offday"
    assert config.day_type(datetime(2026, 12, 25).date()) == "offday"
    assert config.day_type(datetime(2027, 1, 1).date()) == "offday"
    assert config.day_type(datetime(2026, 12, 2).date()) == "weekday"
    assert config.day_type(datetime(2026, 10, 12).date()) == "weekday"  # Columbus Day: weekday, flagged only
    assert datetime(2026, 10, 12).date() in config.flag_only_days()


# ---------------------------------------------------------------- Phase 2: newest trip data
LISTING = """<ListBucketResult>
<Contents><Key>JC-202608-citibike-tripdata.csv.zip</Key></Contents>
<Contents><Key>JC-202609-citibike-tripdata.csv.zip</Key></Contents>
<Contents><Key>JC-202610-citibike-tripdata.zip</Key></Contents>
<Contents><Key>JC-notes.txt</Key></Contents><Contents><Key>202610-citibike-tripdata.zip</Key></Contents>
</ListBucketResult>"""


def test_discovery_picks_the_newest_month_in_either_naming_style():
    keys = trips_source.parse_listing(LISTING)
    assert trips_source.newest_key(keys) == ("202610", "JC-202610-citibike-tripdata.zip")
    both = ["JC-202609-citibike-tripdata.csv.zip", "JC-202610-citibike-tripdata.csv.zip", "JC-202610-citibike-tripdata.zip"]
    assert trips_source.newest_key(both)[0] == "202610"
    with pytest.raises(LookupError):
        trips_source.newest_key(["README.txt"])


def _csv(rows: list[dict]) -> bytes:
    cols = trips_source.EXPECTED_COLUMNS
    return pd.DataFrame(rows, columns=cols).to_csv(index=False).encode()


def _row(ride: str, **kw) -> dict:
    base = dict(ride_id=ride, rideable_type="electric_bike", started_at="2026-10-05 08:00:00", ended_at="2026-10-05 08:10:00",
                start_station_name="A", start_station_id="JC001", end_station_name="B", end_station_id="JC002",
                start_lat=40.7, start_lng=-74.0, end_lat=40.7, end_lng=-74.0, member_casual="member")
    base.update(kw)
    return base


def test_nested_zips_and_duplicate_months_are_extracted_and_deduplicated(tmp_path):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as z:
        z.writestr("part1.csv", _csv([_row("a"), _row("b")]))
    outer = tmp_path / "JC-202610-citibike-tripdata.zip"
    with zipfile.ZipFile(outer, "w") as z:
        z.writestr("JC-202610-citibike-tripdata.csv", _csv([_row("a"), _row("b"), _row("c")]))  # the full file
        z.writestr("chunks/JC-202610-1.zip", inner.getvalue())  # the same trips again as a nested chunk
        z.writestr("__MACOSX/junk.csv", b"junk")
    trips = trips_source.extract_trips(outer)
    assert sorted(trips["ride_id"]) == ["a", "b", "c"]


def test_wrong_columns_fail_loudly(tmp_path):
    bad = tmp_path / "JC-202611-citibike-tripdata.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("x.csv", "ride_id,started_at\n1,2026-11-01\n")
    with pytest.raises(trips_source.SchemaError):
        trips_source.extract_trips(bad)


def test_october_history_is_loaded(oct_history):
    m = oct_history.meta
    assert m["month"] == "2026-10" and m["stations"] == 108 and m["source_file"].startswith("JC-202610")
    assert m["day_counts"] == {"weekday": 22, "offday": 9}
    assert "2026-10-12" in m["flagged_days"]  # Columbus Day flagged in the data report
    assert m["trips_without_end_station"] == 394 and m["trips_ending_outside_jc_hb"] == 286  # reported separately


def test_september_fallback_reproduces_known_numbers(sept_raw, sept_history):
    """The fallback file must still give our A2 numbers."""
    m = sept_raw["meta"]
    assert m["trips"] == 106_617 and m["stations"] == 108
    assert m["trips_without_end_station"] == 331 and m["trips_ending_outside_jc_hb"] == 274  # two separate counts
    assert m["holidays_used"] == {"2026-09-07": "Labor Day"}
    i = sept_history.index["JC115"]
    net = (sept_history.arr["weekday"][i] - sept_history.dep["weekday"][i])[28:40].sum()  # 7:00-10:00 am
    assert 70 <= net <= 80, net


def test_rates_are_shrunk_and_new_stations_borrow_neighbours(oct_history):
    dep, arr = oct_history.rates("JC141", "weekday", 40.69, -74.06)  # not in the trip data
    assert dep.shape == (96,) and dep.sum() > 0 and not oct_history.has("JC141")
