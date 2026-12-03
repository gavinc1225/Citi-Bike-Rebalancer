"""FastAPI app. Times are replay times in Sept 2026; all planning logic lives here, not in the UI."""

from __future__ import annotations

import json
import math
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app import audit, clock, config, dayplanner, engine, forecast, history, invariants, live, sources, store
from app import pace as pace_mod
from app.constants import DEFAULT_MAX_WALK_KM, LABEL_THRESHOLD, is_offday
from app.data import load
from app.geo import haversine_km
from app.grounding import default_grounder, is_out_of_area
from app.service_area import in_service_area
from app.planner import (
    DRIVE_KMH,
    Move,
    Step,
    count_useful,
    plan_nearest_first,
    plan_value_per_minute,
    plan_van,
    rider_steps,
    van_steps,
)

REPLAY_START, REPLAY_END = datetime(2026, 9, 1), datetime(2026, 10, 1)
REPLAY_PERIOD = "2026-09"
MODEL_LABEL = {"hist": "historical average", "gbm": "gradient boosting"}


@asynccontextmanager
async def lifespan(_: FastAPI):
    load()  # fail fast and keep the first request quick
    default_grounder()
    yield


app = FastAPI(title="Citi Bike Rebalancer", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(RequestValidationError)
async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's default 422 echoes the bad input back. JSON allows NaN/Infinity in requests (Python's parser
    accepts them) but not in responses, so echoing them crashed with a 500 (red-team R4). Replace them first."""

    def clean(x: object) -> object:
        if isinstance(x, float) and not math.isfinite(x):
            return str(x)
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items()}
        if isinstance(x, (list, tuple)):
            return [clean(v) for v in x]
        return x

    return JSONResponse(status_code=422, content={"detail": clean(jsonable_encoder(exc.errors()))})


def _local(at: datetime) -> datetime:
    """Replay times are New York wall-clock times. A time with a zone or offset ("Z", "-04:00") is converted
    to New York time; comparing it as-is with naive times raised TypeError and a 500 (red-team R1)."""
    return at.astimezone(forecast.NY).replace(tzinfo=None) if at.tzinfo else at


def _check_at(at: datetime) -> datetime:
    at = _local(at)
    if not REPLAY_START <= at < REPLAY_END:
        raise HTTPException(422, "replay time must be in September 2026")
    return at


def _replay_window(at: datetime, window: int) -> int:
    """Clip the window so it never runs past the last hour of data (red-team R5: Sept 30 11 pm + 12 h
    planned 11 hours into October with no data behind them)."""
    hours_left = math.ceil((REPLAY_END - at.replace(minute=0, second=0, microsecond=0)).total_seconds() / 3600)
    return max(1, min(window, hours_left))


def _coords() -> dict[str, tuple[float, float]]:
    return load().coords()


def _name(sid: str | None) -> str | None:
    return None if sid is None else str(load().by_id[sid]["name"])


def _num(x: float) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), 2)


def _window_text(hours: list[datetime]) -> str:
    start, end = hours[0], hours[-1] + timedelta(hours=1)
    fmt = lambda t: t.strftime("%I %p").lstrip("0").lower().replace(" ", " ")  # noqa: E731
    return f"{start:%a %b} {start.day}, {fmt(start)}–{fmt(end)}"


# Reliability tiers come from the A3 planner evaluation (docs/a3/results/e3_planner.json): share of planned
# moves that helped on what actually happened, by when the plan is for.
def _reliability(start: datetime) -> dict:
    hour = start.hour
    if is_offday(start.date()):
        return {"level": "low", "note": "Weekends and holidays: in testing only about 1 in 3 planned moves helped. "
                "Treat this as a rough guide and check the station before moving bikes."}
    # Ends at 8 am: a 9 am plan covers 9 am-noon, after the peak. Measured on the held-out week, 9 am starts
    # helped only 48% of the time vs 79-93% for 6-8 am (notebooks/accuracy_by_day.ipynb).
    if 6 <= hour <= 8:
        return {"level": "higher", "note": "Weekday morning peak: in testing about 96% of planned moves helped."}
    if 16 <= hour <= 19:
        return {"level": "medium", "note": "Weekday evening peak: in testing about 64% of planned moves helped. "
                "Check the station before moving bikes."}
    return {"level": "low", "note": "Outside the weekday commute peaks this forecast was not tested. "
            "Treat this as a rough guide and check the station before moving bikes."}


def _log_event(**fields: object) -> None:
    """One structured JSON line per request of interest. Never include coordinates or other personal data."""
    print(json.dumps({"event": "rebalancer", **fields}, separators=(",", ":")), flush=True)


def _live_or_503(context: str) -> live.LiveSnapshot:
    try:
        return live.get_snapshot()
    except live.FeedUnavailable as exc:
        _log_event(kind=context, source="live", status=503, reason=str(exc))
        raise HTTPException(503, f"Live data unavailable: {exc}. Use Replay mode instead.") from exc


def _live_sources(snap: live.LiveSnapshot) -> dict:
    out = sources.describe(
        [sources.GBFS_INFO, sources.live_status_source(snap.feed_age_s)], sources.REGION, sources.LIVE_PERIOD
    )
    # The Sept 2026 trip data fails the strict period rule for a live request. We restrict instead of exclude:
    # it is used only as a labelled historical demand prior (see docs/a3, risk R2).
    out["sources_restricted"] = [{
        "id": sources.TRIP_DATA.source_id,
        "title": f"Citi Bike JC trip data, {history.load().month_name()}",
        "reason": f"period {history.load().meta['month']} differs from a live request: used only as a labelled historical demand prior",
    }]
    return out


@app.get("/api/stations")
def stations() -> list[dict]:
    return load().stations


@app.get("/api/state")
def state(
    at: datetime = Query(datetime(2026, 9, 29, 7)),
    window: int = Query(3, ge=1, le=12),
    model: Literal["hist", "gbm"] = "hist",
) -> dict:
    at = _check_at(at)
    window = _replay_window(at, window)
    fc = forecast.forecast_window(at, window, model)
    rows = [
        {
            "id": sid,
            "forecast_net": _num(r.net),
            "forecast_dep": _num(r.dep),
            "forecast_arr": _num(r.arr),
            "need": r.need,
            "label": r.label,
            "actual_net": r.actual_net,
        }
        for sid, r in fc.rows.items()
    ]
    counts = fc.counts()
    rc = clock.replay_clock(fc.hours[0])
    return {
        "mode": "replay",
        "as_of": rc.iso,
        "as_of_label": rc.label,
        "at": fc.hours[0].isoformat(),
        "window": window,
        "model_requested": model,
        "model_used": fc.model_used,
        "gbm_available": forecast.gbm_available(fc.hours),
        "has_actual": fc.has_actual,
        "threshold": LABEL_THRESHOLD,
        "counts": counts,
        "stations": rows,
    }


def _current_pace(h: history.History, clk: clock.Clock, day_type: str) -> pace_mod.Pace:
    """Today's pace from the SQLite recordings, or 1.0 ("typical") where none exist (e.g. serverless hosting)."""
    if not store.DB_PATH.exists():
        return pace_mod.Pace(day_type=day_type, reason="no live recordings on this server")
    try:
        con = store.connect()
        day_start = clk.as_of.replace(hour=config.cfg().pace.day_start_hour, minute=0, second=0, microsecond=0)
        series = store.all_series(con, int(day_start.timestamp()), int(clk.as_of.timestamp()))
        p = pace_mod.pace_from_series(series, h, clk.as_of, day_type)
        for sid, ts, delta in p.operator_moves:
            store.log_operator_move(con, ts, sid, delta)
        con.close()
        return p
    except Exception as exc:  # a broken store must never break the app
        return pace_mod.Pace(day_type=day_type, reason=f"live recordings unreadable ({type(exc).__name__})")


def _engine_result(context: str) -> tuple[engine.EngineResult, live.LiveSnapshot]:
    snap = _live_or_503(context)
    clk = clock.live_clock()
    h = history.load()
    day_type = config.day_type(clk.as_of.date())
    return engine.evaluate(snap, h, clk, _current_pace(h, clk, day_type)), snap


@app.get("/api/live/state")
def live_state() -> dict:
    """Every station's state: live counts + newest history x today's pace, projected through midnight."""
    res, snap = _engine_result("live_state")
    stations = [engine.summary(res, sid) for sid in res.states]
    resp = {
        "source": "live",
        "mode": "live",
        "as_of": res.clock.iso,
        "as_of_label": res.clock.label,
        "day_type": res.day_type,
        "forecast_source": res.history.source_label(res.day_type),
        "pace": res.pace.to_dict(res.history),
        "counts": res.counts(),
        "feed_age_s": round(snap.feed_age_s, 1),
        "feed_updated": snap.last_updated,
        "excluded_stations": len(snap.excluded),
        "audit": audit.summarize(snap.stations),
        "stations": stations,
        **_live_sources(snap),
    }
    return invariants.enforce_state(resp)


@app.get("/api/live/station/{station_id}")
def live_station(station_id: str) -> dict:
    """One station's card: numbers now, today's pace, the rest of today, the decision, and data checks."""
    res, _ = _engine_result("live_station")
    if station_id not in res.states:
        raise HTTPException(404, f"unknown station {station_id}")
    actual: list[dict] = []
    if store.DB_PATH.exists():
        try:
            con = store.connect()
            day_start = res.clock.as_of.replace(hour=0, minute=0, second=0, microsecond=0)
            actual = [{"t": datetime.fromtimestamp(t, res.clock.as_of.tzinfo).isoformat(timespec="minutes"), "bikes": b}
                      for t, b, _bd, _fl in store.series(con, station_id, int(day_start.timestamp()), int(res.clock.as_of.timestamp()))]
            con.close()
        except Exception:
            actual = []
    out = engine.detail(res, station_id, actual)
    bad = invariants.check_station(out, out["as_of"])
    if bad and invariants.strict():
        raise invariants.InvariantViolation(bad)
    if bad:
        invariants.quarantine(out, bad)
    return out


@app.get("/api/audit")
def audit_report() -> dict:
    """Data checks across the live feed: counts by check code, plus every station with its checks."""
    snap = _live_or_503("audit")
    return {
        "as_of": clock.live_clock().iso,
        "feed_age_s": round(snap.feed_age_s, 1),
        "counts": audit.summarize(snap.stations),
        "stations": [
            {"id": sid, "name": st.name or sid, "checks": [c.to_dict() for c in st.checks]}
            for sid, st in snap.stations.items() if st.checks
        ],
    }


@app.get("/api/station/{station_id}/profile")
def station_profile(station_id: str) -> dict:
    b = load()
    if station_id not in b.by_id:
        raise HTTPException(404, f"unknown station {station_id}")

    def series(offday: int) -> list[dict]:
        return [
            {"hour": h, "dep": _num(dep), "arr": _num(arr), "net": _num(net)}
            for h, (dep, arr, net) in enumerate(b.hist[station_id][offday])
        ]

    deps = b.dep[station_id]
    days = b.hours // 24
    daily = [
        {"date": (b.start + timedelta(days=d)).date().isoformat(), "dep": sum(deps[d * 24 : d * 24 + 24])}
        for d in range(days)
    ]
    info = b.by_id[station_id]
    return {
        "id": station_id,
        "name": info["name"],
        "role": info["role"],
        "weekday": series(0),
        "offday": series(1),
        "daily_departures": daily,
    }


@app.get("/api/day")
def day(date_: date = Query(date(2026, 9, 29), alias="date")) -> dict:
    """Actual hourly net flow per station for one day (map playback)."""
    if not REPLAY_START.date() <= date_ < REPLAY_END.date():
        raise HTTPException(422, "date must be in September 2026")
    b = load()
    first = b.hour_index(datetime.combine(date_, datetime.min.time()))
    assert first is not None
    hours = range(first, first + 24)
    return {
        "date": date_.isoformat(),
        "net": {sid: [b.arr[sid][i] - b.dep[sid][i] for i in hours] for sid in b.ids},
        "system_trips": [sum(b.dep[sid][i] for sid in b.ids) for i in hours],
    }


@app.get("/api/geocode")
def geocode(q: str = Query(..., min_length=1, max_length=100)) -> dict:
    """Match free text to a station. `confident` is False when the best match is only a closest guess."""
    st = load().by_id
    results = [{**r, "lat": st[r["id"]]["lat"], "lng": st[r["id"]]["lng"]} for r in default_grounder().search(q, k=3)]
    if is_out_of_area(q):
        note = "That looks outside Jersey City and Hoboken. Tap the map to drop a pin instead."
    elif not results:
        note = "No match. Try a station or landmark name, or tap the map."
    elif not results[0]["confident"]:
        note = "No close match. Closest stations (check before choosing):"
    else:
        note = None
    return {"results": results, "confident": bool(results and results[0]["confident"]), "note": note}


@app.get("/api/evidence")
def evidence() -> dict:
    return load().evidence


@app.get("/api/system")
def system() -> dict:
    b = load()
    out = {"daily": b.daily, "hourly": b.hourly}
    try:
        h = history.load()
        clk = clock.live_clock()
        out["engine"] = {
            "as_of": clk.iso,
            "config": config.raw(),
            "history": h.meta,
            "pace": _current_pace(h, clk, config.day_type(clk.as_of.date())).to_dict(h),
        }
    except Exception as exc:  # the Activity tab must still work if the new history is missing
        out["engine"] = {"error": f"{type(exc).__name__}: {exc}"}
    return out


# ------------------------------------------------------------------------- planning


class PlanRequest(BaseModel):
    # strict: no silent coercion of true -> 1 or "10" -> 10 (red-team R6). Ints are still accepted for floats.
    lat: float = Field(ge=40.6, le=40.85, strict=True)
    lng: float = Field(ge=-74.2, le=-73.9, strict=True)
    at: datetime = datetime(2026, 9, 29, 7)
    window: int = Field(3, ge=1, le=12, strict=True)
    model: Literal["hist", "gbm"] = "hist"
    mode: Literal["rider", "van", "commute"] = "rider"
    end_lat: float | None = Field(None, ge=40.6, le=40.85, strict=True)  # commute destination
    end_lng: float | None = Field(None, ge=-74.2, le=-73.9, strict=True)
    extra_min: int = Field(5, ge=0, le=15, strict=True)  # commute: extra minutes the rider accepts
    moves: int = Field(10, ge=1, le=40, strict=True)
    max_walk_km: float = Field(DEFAULT_MAX_WALK_KM, gt=0, le=5, strict=True)
    van_capacity: int = Field(20, ge=1, le=60, strict=True)
    source: Literal["replay", "live"] = "replay"


def _step_dict(step: Step) -> dict:
    return {**step.to_dict(), "from_name": _name(step.from_), "to_name": _name(step.to)}


def _totals(steps: list[Step]) -> dict:
    rides = [s for s in steps if s.kind == "ride"]
    drives = [s for s in steps if s.kind == "drive"]
    moved = sum(s.bikes for s in rides) + sum(-s.bikes for s in drives if s.bikes < 0)
    return {
        "moves": len(rides) + len(drives),
        "km": round(sum(s.km for s in steps), 2),
        "minutes": round(sum(s.minutes for s in steps), 1),
        "walk_km": round(sum(s.km for s in steps if s.kind == "walk"), 2),
        "ride_km": round(sum(s.km for s in steps if s.kind == "ride"), 2),
        "bikes_fixed": int(moved),
    }


def _rider_plan(req: PlanRequest, fc: forecast.WindowForecast, need: dict[str, int]) -> dict:
    coords = _coords()
    start = (req.lat, req.lng)
    vpm = plan_value_per_minute(start, need, coords, req.moves, req.max_walk_km)
    near = plan_nearest_first(start, need, coords, req.moves)
    steps, near_steps = rider_steps(vpm, need), rider_steps(near, need)
    totals, near_totals = _totals(steps), _totals(near_steps)

    actual = fc.actual() if fc.has_actual else None
    if actual is not None:
        totals["useful_on_actual"] = count_useful(vpm, actual)
        near_totals["useful_on_actual"] = count_useful(near, actual)

    reachable = [s for s, n in need.items() if n >= 1 and haversine_km(*start, *coords[s]) <= req.max_walk_km]
    explanation = [_forecast_line(fc)]
    empty_reason = None
    if not vpm:
        if fc.source == "live":
            empty_reason = (
                f"No station within {req.max_walk_km:g} km of you is about to overflow, so there is nothing to pick up "
                "nearby right now. Try another spot or check again later."
                if not reachable else "No station is about to run short of bikes, so there is nowhere to take them."
            )
        else:
            empty_reason = (
                f"No surplus stations within {req.max_walk_km:g} km of you at this time — try a larger window"
                if not reachable else "No deficit stations need bikes in this window."
            )
    else:
        explanation.append(f"{len(reachable)} surplus station{'s' if len(reachable) != 1 else ''} "
                           f"within a {req.max_walk_km:g} km walk of your start.")
        explanation.append(_first_move_line(vpm[0], need, fc))
        explanation.append(
            f"Value-per-minute: {totals['bikes_fixed']} bikes in ~{totals['minutes']:.0f} min. "
            f"Nearest-first: {near_totals['bikes_fixed']} bikes in ~{near_totals['minutes']:.0f} min."
        )
        if actual is not None:
            explanation.append(
                f"On what actually happened, {totals['useful_on_actual']} of {len(vpm)} moves would have helped "
                f"(nearest-first: {near_totals['useful_on_actual']} of {len(near)})."
            )
    return {
        "steps": [_step_dict(s) for s in steps],
        "totals": totals,
        "comparison": {"name": "nearest-first", "steps": [_step_dict(s) for s in near_steps], "totals": near_totals},
        "explanation": explanation,
        "empty_reason": empty_reason,
    }


def _van_plan(req: PlanRequest, fc: forecast.WindowForecast, need: dict[str, int]) -> dict:
    coords = _coords()
    start = (req.lat, req.lng)
    stops = plan_van(start, need, coords, req.moves, req.van_capacity)
    steps = van_steps(need, stops, start, coords)
    totals = _totals(steps)
    picked = sum(s.bikes for s in stops if s.bikes > 0)
    explanation = [
        _forecast_line(fc),
        f"Van mode is untested: assumes {DRIVE_KMH:g} km/h driving, 1 min per stop, capacity {req.van_capacity}.",
    ]
    if stops:
        explanation.append(
            f"{len(stops)} stops: load {picked} bikes, deliver {totals['bikes_fixed']}, "
            f"~{totals['km']:.1f} km after 2-opt reordering."
        )
    return {
        "steps": [_step_dict(s) for s in steps],
        "totals": totals,
        "comparison": None,
        "explanation": explanation,
        "empty_reason": None if stops else "No surplus and deficit stations to pair in this window.",
    }


def _forecast_line(fc: forecast.WindowForecast) -> str:
    c = fc.counts()
    if fc.source == "live":
        return (
            f"Live inventory (feed {fc.feed_age_s:.0f} s old) plus the Sept 2026 average-demand forecast for the next "
            f"{len(fc.hours)} h: {c['surplus']} stations will overflow, {c['deficit']} will run empty."
        )
    return (
        f"Forecast ({MODEL_LABEL[fc.model_used]}) for {_window_text(fc.hours)}: "
        f"{c['surplus']} stations in surplus, {c['deficit']} in deficit "
        f"(±{LABEL_THRESHOLD} bikes)."
    )


def _first_move_line(m: Move, need: dict[str, int], fc: forecast.WindowForecast) -> str:
    pick, drop = fc.rows[m.pickup], fc.rows[m.dropoff]
    if fc.source == "live" and pick.bikes is not None and drop.bikes is not None:
        return (
            f"First move: {_name(m.pickup)} holds {pick.bikes} of {pick.capacity} bikes and is forecast to overflow "
            f"by {need[m.pickup]}; {_name(m.dropoff)} holds {drop.bikes} and is forecast to run short by "
            f"{-need[m.dropoff]}. {m.minutes:.0f} min for the pair."
        )
    return (
        f"First move: {_name(m.pickup)} is forecast {need[m.pickup]:+d} and {_name(m.dropoff)} {need[m.dropoff]:+d}; "
        f"{m.minutes:.0f} min for the pair, the best value per minute available."
    )


def _live_plan(req: PlanRequest) -> dict:
    """Plan from the whole-day engine: moves are scored by the missed trips they avoid for the rest of today."""
    res, snap = _engine_result("plan")
    states = res.states
    start = (req.lat, req.lng)
    if req.mode == "van":
        raise HTTPException(422, "Van mode is not available with live data yet; use rider mode.")
    commute = req.mode == "commute"
    end = (req.end_lat, req.end_lng) if commute else None
    baseline = trip = 0.0
    if commute:
        moves, baseline, trip = dayplanner.plan_commute(states, start, end, req.extra_min, max_walk_km=req.max_walk_km)
    else:
        moves = dayplanner.plan_day(states, start, req.moves, req.max_walk_km)
    steps = dayplanner.day_steps(moves, states)
    if commute and moves:
        steps.append(dayplanner.finish_walk(moves, states, end))
    coords = {sid: (st.live.lat, st.live.lng) for sid, st in states.items() if st.proj is not None}
    need = {}
    for sid, st in states.items():
        if st.proj is None:
            continue
        if st.live.can_pickup and st.decision.label in ("Has spare", "Will fill up"):
            need[sid] = max(st.decision.spare_bikes, st.decision.docks_to_free)
        elif st.live.can_dropoff and st.decision.label == "Will run out":
            need[sid] = -st.decision.needed_bikes
    near = [] if commute else plan_nearest_first(start, need, coords, req.moves)
    value, near_value = dayplanner.evaluate_moves(states, moves), dayplanner.evaluate_moves(states, near)

    def names(sid: str) -> str:
        return states[sid].live.name or sid

    def sd(step: Step) -> dict:
        nm = lambda i: "your destination" if i == "destination" else names(i)  # noqa: E731
        return {**step.to_dict(), "from_name": nm(step.from_) if step.from_ else None, "to_name": nm(step.to)}

    def totals(st: list[Step], n: int, v: float) -> dict:
        t = _totals(st)
        t.update(moves=n, bikes_fixed=n, missed_trips_avoided=round(v, 2))
        return t

    summaries = {sid: engine.summary(res, sid) for sid in states}
    explanation = [
        f"As of {res.clock.label}: {res.counts()['Will run out']} stations will run out of bikes and "
        f"{res.counts()['Will fill up']} will fill up before midnight.",
        f"Forecast: {res.history.source_label(res.day_type)} scaled by today's pace ({res.pace.label(res.history)}).",
    ]
    if moves:
        m = moves[0]
        p, t = states[m.pickup], states[m.dropoff]
        explanation.append(
            f"First move: take a bike from {names(m.pickup)} ({p.live.bikes} bikes now; {p.decision.chip.lower()}) to "
            f"{names(m.dropoff)} ({t.decision.reason.split(';')[0].rstrip('.')}). Avoids about {m.value:.1f} missed trips today."
        )
        explanation.append(
            f"Value per minute: avoids about {value:.1f} missed trips today in ~{sum(x.minutes for x in steps):.0f} min. "
            f"Nearest-first would avoid about {near_value:.1f}."
        )
    empty_reason = None if moves else "No moves needed right now"
    if commute:
        explanation = explanation[:1]
        if moves:
            m = moves[0]
            explanation.append(
                f"On your way: take a bike from {names(m.pickup)} ({states[m.pickup].decision.chip.lower()}) to "
                f"{names(m.dropoff)} ({states[m.dropoff].decision.reason.split(';')[0].rstrip('.')}). "
                f"Your trip takes about {trip:.0f} min instead of {baseline:.0f} (+{max(0.0, trip - baseline):.0f}) and avoids "
                f"about {value:.1f} missed trips today.")
            explanation.append("The app cannot see Citi Bike points or payouts; check the Citi Bike app for any reward on these stations.")
        else:
            empty_reason = f"No helpful move fits within +{req.extra_min} min of your trip. Ride as usual, or allow more extra time."
    elif not moves and not any(st.decision.label in ("Will run out", "Will fill up") for st in states.values()):
        empty_reason = "No moves needed right now: no station is expected to run out or fill up today."
    elif not moves:
        empty_reason = ("No moves needed right now that help within your walking distance. Some stations will "
                        "run out or fill up, but no move near you reduces missed trips.")
    resp = {
        "mode": req.mode, "source": "live", "model_used": "hist", "as_of": res.clock.iso, "as_of_label": res.clock.label,
        "at": res.clock.iso, "window": req.window, "start": {"lat": req.lat, "lng": req.lng}, "has_actual": False,
        "reliability": _plan_reliability(res), "pace": res.pace.to_dict(res.history),
        "feed_age_s": round(snap.feed_age_s, 1), "excluded_stations": len(snap.excluded), **_live_sources(snap),
        "steps": [sd(x) for x in steps], "totals": totals(steps, len(moves), value),
        "comparison": None if commute else {"name": "nearest-first", "steps": [sd(x) for x in dayplanner.day_steps(near, states)],
                                            "totals": totals(dayplanner.day_steps(near, states), len(near), near_value)},
        "explanation": explanation, "empty_reason": empty_reason,
    }
    if commute:
        resp["end"] = {"lat": req.end_lat, "lng": req.end_lng}
        resp["totals"].update(baseline_minutes=round(baseline, 1), trip_minutes=round(trip, 1),
                              extra_minutes=round(max(0.0, trip - baseline), 1))
    bad = invariants.check_plan(resp, summaries)
    if bad and invariants.strict():
        raise invariants.InvariantViolation(bad)
    _log_event(kind="plan", source="live", mode=req.mode, status=200, moves=len(moves), empty_reason=empty_reason,
               feed_age_s=resp["feed_age_s"], pace=round(res.pace.value, 2), pace_source=res.pace.source)
    return resp


def _plan_reliability(res: engine.EngineResult) -> dict:
    base = _reliability(res.clock.as_of.replace(tzinfo=None))
    if res.pace.source != "live":
        base = {**base, "note": base["note"] + " Today's pace is not measured on this server, so the forecast assumes a typical day."}
        if base["level"] == "higher":
            base["level"] = "medium"
    return base


@app.post("/api/plan")
def plan(req: PlanRequest) -> dict:
    if not in_service_area(req.lat, req.lng):
        _log_event(kind="plan", source=req.source, mode=req.mode, status=422, reason="outside_service_area")
        raise HTTPException(
            422, "That start point is outside Jersey City and Hoboken (across the river or in the water). "
            "Pick a spot in Jersey City or Hoboken instead."
        )
    if req.mode == "commute":
        if req.source != "live":
            raise HTTPException(422, "Commute mode uses live data; switch to Live now.")
        if req.end_lat is None or req.end_lng is None:
            raise HTTPException(422, "Commute mode needs a destination.")
        if not in_service_area(req.end_lat, req.end_lng):
            raise HTTPException(422, "That destination is outside Jersey City and Hoboken. Pick a spot in Jersey City or Hoboken.")
        if haversine_km(req.lat, req.lng, req.end_lat, req.end_lng) < 0.1:
            raise HTTPException(422, "Your start and destination are the same place. Pick a destination somewhere else.")
    if req.source == "replay":
        req.at = _check_at(req.at)
        req.window = _replay_window(req.at, req.window)
    if req.source == "live":
        return _live_plan(req)
    fc = forecast.forecast_window(req.at, req.window, req.model)
    meta = sources.describe([sources.TRIP_DATA], sources.REGION, REPLAY_PERIOD)
    need = fc.need()
    body = _van_plan(req, fc, need) if req.mode == "van" else _rider_plan(req, fc, need)
    _log_event(
        kind="plan", source=req.source, mode=req.mode, model=fc.model_used, window=req.window, status=200,
        moves=body["totals"]["moves"] if body["steps"] else 0, empty_reason=body["empty_reason"],
        feed_age_s=meta.get("feed_age_s"),
    )
    return {
        "mode": req.mode,
        "source": req.source,
        "as_of": clock.replay_clock(fc.hours[0]).iso,
        "as_of_label": clock.replay_clock(fc.hours[0]).label,
        "model_used": fc.model_used,
        "at": fc.hours[0].isoformat(),
        "window": req.window,
        "start": {"lat": req.lat, "lng": req.lng},
        "has_actual": fc.has_actual,
        "reliability": _reliability(forecast.now_ny() if req.source == "live" else fc.hours[0]),
        **meta,
        **body,
    }


@app.post("/api/explain")
def explain() -> JSONResponse:
    return JSONResponse(
        status_code=501,
        content={"detail": "Not implemented: the LLM explanation is disabled by design (no LLM in the core loop)."},
    )

