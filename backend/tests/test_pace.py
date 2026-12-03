"""Phase 4: today's pace from live snapshots (synthetic ones built from the September trip file)."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app import clock, config
from app.pace import pace_from_series
from app.synth import series_from_trips


@pytest.fixture(scope="module")
def sept_series(sept_trips, sept_history):
    return {d: series_from_trips(sept_trips, date(2026, 9, d), sept_history.ids) for d in (29, 27)}


def pace_at(series, history, day: int, hour: int = 15):
    as_of = clock.to_ny(datetime(2026, 9, day, hour, 0))
    return pace_from_series(series, history, as_of, config.day_type(as_of.date()))


def test_normal_weekday_is_about_typical(sept_series, sept_history):
    p = pace_at(sept_series[29], sept_history, 29)
    assert p.source == "live" and 0.9 <= p.value <= 1.1, p.value


def test_the_sept_27_dip_is_well_below_typical(sept_series, sept_history):
    p = pace_at(sept_series[27], sept_history, 27)
    assert p.source == "live" and p.value < 0.7, p.value


def test_one_truck_jump_is_logged_and_does_not_change_pace(sept_series, sept_history):
    base = pace_at(sept_series[29], sept_history, 29)
    sid = min(sept_history.ids, key=lambda i: sept_history.activity[60]["weekday"][sept_history.index[i]][-1])  # quietest station
    rows = list(sept_series[29][sid])
    cut = next(i for i, r in enumerate(rows) if datetime.fromtimestamp(r[0], clock.tz()).hour == 11)
    jumped = dict(sept_series[29])
    jumped[sid] = rows[:cut] + [(t, b + 12, bd, fl) for (t, b, bd, fl) in rows[cut:]]  # a truck drops 12 bikes
    p = pace_at(jumped, sept_history, 29)
    assert [(s, d) for s, _t, d in p.operator_moves if s == sid] == [(sid, 12)]
    assert abs(p.value - base.value) < 0.01


def test_not_enough_recorded_history_means_typical(sept_series, sept_history):
    short = {s: rows[:20] for s, rows in sept_series[29].items()}  # 20 minutes
    as_of = clock.to_ny(datetime(2026, 9, 29, 5, 25))
    p = pace_from_series(short, sept_history, as_of, "weekday")
    assert p.source == "typical" and p.value == 1.0 and "min of live history" in p.reason


def test_pace_is_clipped(sept_series, sept_history):
    quiet = {s: [(t, rows[0][1], 0, "") for (t, *_r) in rows] for s, rows in sept_series[29].items()}  # nothing ever moves
    p = pace_at(quiet, sept_history, 29)
    assert p.value == config.cfg().pace.clip_min


def test_stale_or_glitchy_rows_are_left_out(sept_series, sept_history):
    flagged = {s: [(t, b, bd, "STALE") for (t, b, bd, _f) in rows] for s, rows in sept_series[29].items()}
    p = pace_at(flagged, sept_history, 29)
    assert p.source == "typical"


def test_a_recording_gap_does_not_bias_pace(sept_series, sept_history):
    """The collector was off from 9 am to noon: those hours are left out of both live and expected activity."""
    def hour(t):
        return datetime.fromtimestamp(t, clock.tz()).hour

    gapped = {s: [r for r in rows if not 9 <= hour(r[0]) < 12] for s, rows in sept_series[29].items()}
    full = pace_at(sept_series[29], sept_history, 29)
    p = pace_at(gapped, sept_history, 29)
    assert p.source == "live" and abs(p.value - full.value) < 0.1
    assert 0.9 <= p.value <= 1.1
