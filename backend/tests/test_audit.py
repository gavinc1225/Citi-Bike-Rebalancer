"""Phase 3: the feed audit. Every check code fires at least once, on fixtures (no network)."""

from __future__ import annotations

import pytest

from app import audit, clock, history
from tests.helpers import GROVE, WED_315, snapshot_at

IDS = history.load().ids
A, B, C = IDS[0], IDS[1], IDS[2]
NOW = clock.to_ny(WED_315).timestamp()


def codes(st) -> set[str]:
    return {c.code for c in st.checks}


def test_healthy_station_has_no_checks():
    snap = snapshot_at(WED_315, [A, B])
    assert snap.stations[A].checks == [] and snap.stations[A].usable and snap.stations[A].usable_slots == 30


def test_stale_station_is_blocked():
    st = snapshot_at(WED_315, [A, B], overrides={A: {"last_reported": int(NOW) - 15 * 60}}).stations[A]
    assert "STALE" in codes(st) and st.blocked


def test_not_renting_blocks_pickups_only():
    st = snapshot_at(WED_315, [A, B], overrides={A: {"is_renting": False}}).stations[A]  # true/false booleans are accepted
    assert "NOT_RENTING" in codes(st) and not st.can_pickup and st.can_dropoff and not st.blocked


def test_not_returning_blocks_dropoffs_only():
    st = snapshot_at(WED_315, [A, B], overrides={A: {"is_returning": 0}}).stations[A]
    assert "NOT_RETURNING" in codes(st) and st.can_pickup and not st.can_dropoff and not st.blocked


def test_not_installed_blocks_everything():
    st = snapshot_at(WED_315, [A, B], overrides={A: {"is_installed": 0}}).stations[A]
    assert "NOT_INSTALLED" in codes(st) and st.blocked and not st.can_pickup and not st.can_dropoff


def test_no_capacity_blocks():
    st = snapshot_at(WED_315, [A, B], capacity={A: 0, B: 30}).stations[A]
    assert "NO_CAPACITY" in codes(st) and st.blocked


def test_new_station_with_zero_capacity_warns_about_history_and_blocks_on_capacity():
    snap = snapshot_at(WED_315, [A, B], extra_live_only=True)  # JC141, capacity 0, not in the trip data
    st = snap.stations["JC141"]
    assert {"NO_HISTORY", "NO_CAPACITY"} <= codes(st) and snap.extra == ["JC141"]


def test_unaccounted_docks_warn_but_do_not_block():
    st = snapshot_at(WED_315, [A, B], overrides={A: dict(num_bikes_available=10, num_docks_available=10)}).stations[A]  # 10 of 30 unaccounted
    assert "UNACCOUNTED_DOCKS" in codes(st) and st.unaccounted == 10 and st.usable


def test_overflow_parking_warns():
    st = snapshot_at(WED_315, [A, B], overrides={A: dict(num_bikes_available=34, num_docks_available=0)}).stations[A]
    assert "OVERFLOW" in codes(st) and st.usable


def test_negative_value_is_a_glitch():
    st = snapshot_at(WED_315, [A, B], overrides={A: dict(num_bikes_available=-3)}).stations[A]
    assert "GLITCH" in codes(st) and st.blocked


def test_jump_larger_than_capacity_keeps_the_last_good_reading():
    snapshot_at(WED_315, [A, B], bikes=5)  # a good reading first (sets the last good snapshot)
    snap = snapshot_at(WED_315, [A, B], overrides={A: dict(num_bikes_available=500, num_docks_available=0)}, reset=False)
    st = snap.stations[A]
    assert "GLITCH" in codes(st) and st.blocked and st.from_last_good and st.bikes == 5


def test_station_missing_from_the_live_feed():
    snap = snapshot_at(WED_315, [A, B])
    assert "MISSING_LIVE" in codes(snap.stations[C]) and snap.stations[C].blocked


def test_every_code_is_covered():
    seen: set[str] = set()
    for over, kw in [
        ({A: {"last_reported": int(NOW) - 900}}, {}), ({A: {"is_renting": 0}}, {}), ({A: {"is_returning": 0}}, {}),
        ({A: {"is_installed": 0}}, {}), ({A: dict(num_bikes_available=10, num_docks_available=10)}, {}),
        ({A: dict(num_bikes_available=34, num_docks_available=0)}, {}), ({A: dict(num_bikes_available=-1)}, {}),
        ({}, {"capacity": {A: 0}}), ({}, {"extra_live_only": True}),
    ]:
        snap = snapshot_at(WED_315, [A, B], overrides=over, **kw)
        for st in snap.stations.values():
            seen |= codes(st)
    assert set(audit.CODES) <= seen, set(audit.CODES) - seen


def test_grove_fixture_has_no_unaccounted_docks_and_reports_out_of_service():
    st = snapshot_at(WED_315, [A, B], capacity={A: 42}, overrides={A: dict(GROVE)}).stations[A]
    assert (st.bikes, st.docks, st.capacity) == (21, 7, 42)
    assert st.out_of_service == 14 and st.unaccounted == 0 and "UNACCOUNTED_DOCKS" not in codes(st)
    assert st.usable_slots == 28  # bikes + free docks: the ceiling for the projection


def test_stale_whole_feed_is_refused():
    from app import live

    with pytest.raises(live.FeedUnavailable, match="stale"):
        snapshot_at(WED_315, [A, B], age=900)
