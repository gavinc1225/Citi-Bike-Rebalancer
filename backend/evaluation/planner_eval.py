"""E3 planner robustness: many start points, ablations over the forecast, failure causes and equity.

A move is *useful* if, on the actual net flow of the window, the pickup still had >= 1 surplus bike and
the dropoff <= -1 (decrementing as moves are applied), exactly as in the A2 replay (app.planner.count_useful).
Start points are seeded, so the run is reproducible.
"""

from __future__ import annotations

import csv
import math
import random
from collections import Counter, defaultdict
from datetime import datetime

from app import forecast
from app.constants import DEFAULT_MAX_WALK_KM, REPO_ROOT
from app.data import load
from app.geo import haversine_km
from app.planner import count_useful, plan_nearest_first, plan_value_per_minute
from app.replay import USER_POINTS

SEED = 4150
MOVES = 10
POINTS_CSV = REPO_ROOT / "docs" / "a3" / "eval" / "start_points.csv"

SCENARIOS = {
    "AM peak, normal weekdays (Sept 24, 25, 29, 30)": ([24, 25, 29, 30], 7),
    "AM peak, Sept 28 (demand drop)": ([28], 7),
    "PM peak, weekdays": ([24, 25, 28, 29, 30], 17),
    "Off-day midday (Sept 26-27)": ([26, 27], 10),
    "Off-day midday, leave-one-day-out (Sept 12, 13, 19, 20)": ([12, 13, 19, 20], 10),
}
LOO_DAYS = {12, 13, 19, 20}  # earlier weekends: forecast from the OTHER off-days only, so no peeking
OFFDAYS_TRAIN = [5, 6, 7, 12, 13, 19, 20]  # off-days in Sept 2-23 (Sept 7 is Labor Day)
MODELS = ["hist", "gbm", "oracle"]


def make_points() -> list[dict]:
    """6 A2 points + 100 seeded points within ~400 m of a station + 20 fringe points 1-2 km from any station."""
    rng = random.Random(SEED)
    b = load()
    coords = list(b.coords().values())
    pts = [{"kind": "a2", "lat": la, "lng": ln} for la, ln in USER_POINTS]
    for _ in range(100):
        la, ln = rng.choice(coords)
        dist_km, bearing = rng.uniform(0, 0.4), rng.uniform(0, 2 * math.pi)
        pts.append({
            "kind": "random",
            "lat": la + dist_km / 111.0 * math.cos(bearing),
            "lng": ln + dist_km / (111.0 * math.cos(math.radians(la))) * math.sin(bearing),
        })
    lats, lngs = [c[0] for c in coords], [c[1] for c in coords]
    while sum(p["kind"] == "fringe" for p in pts) < 20:
        la, ln = rng.uniform(min(lats) - 0.02, max(lats) + 0.02), rng.uniform(min(lngs) - 0.03, max(lngs) + 0.03)
        nearest = min(haversine_km(la, ln, c[0], c[1]) for c in coords)
        if 1.0 <= nearest <= 2.0:
            pts.append({"kind": "fringe", "lat": la, "lng": ln})
    for i, p in enumerate(pts):
        p["id"] = i
        p["lat"], p["lng"] = round(p["lat"], 5), round(p["lng"], 5)
    return pts


def save_points(pts: list[dict]) -> None:
    POINTS_CSV.parent.mkdir(parents=True, exist_ok=True)
    with POINTS_CSV.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["id", "kind", "lat", "lng"])
        w.writeheader()
        w.writerows(pts)


def _loo_need_actual(day: int, h0: int, model: str) -> tuple[dict[str, int], dict[str, int]]:
    """Forecast for an earlier off-day from the other off-days only (leave-one-day-out mean)."""
    b = load()
    others = [d for d in OFFDAYS_TRAIN if d != day]
    need, actual = {}, {}
    for sid in b.ids:
        net_actual = sum(b.arr[sid][(day - 1) * 24 + h] - b.dep[sid][(day - 1) * 24 + h] for h in range(h0, h0 + 3))
        net_hist = sum(
            sum(b.arr[sid][(d - 1) * 24 + h] - b.dep[sid][(d - 1) * 24 + h] for d in others) / len(others)
            for h in range(h0, h0 + 3)
        )
        actual[sid] = net_actual
        need[sid] = net_actual if model == "oracle" else int(round(net_hist))
    return need, actual


def _classify(plan, actual0: dict[str, int]) -> Counter:
    """Why did non-useful moves fail? Replays count_useful and records each failing endpoint's cause."""
    actual, out = dict(actual0), Counter()
    for m in plan:
        pick_ok, drop_ok = actual.get(m.pickup, 0) >= 1, actual.get(m.dropoff, 0) <= -1
        if pick_ok and drop_ok:
            out["useful"] += 1
        else:
            out["not useful"] += 1
            if not pick_ok:
                out["pickup: predicted surplus never happened" if actual0.get(m.pickup, 0) < 1
                    else "pickup: surplus already used by an earlier move"] += 1
            if not drop_ok:
                out["dropoff: predicted deficit never happened" if actual0.get(m.dropoff, 0) > -1
                    else "dropoff: deficit already filled by an earlier move"] += 1
        actual[m.pickup] = actual.get(m.pickup, 0) - 1
        actual[m.dropoff] = actual.get(m.dropoff, 0) + 1
    return out


def _bootstrap(per_point: list[tuple[int, int]], iters: int = 2000) -> tuple[float, float]:
    rng = random.Random(SEED)
    n, rates = len(per_point), []
    for _ in range(iters):
        sample = [per_point[rng.randrange(n)] for _ in range(n)]
        moves = sum(m for _, m in sample)
        rates.append(sum(u for u, _ in sample) / moves if moves else 0.0)
    rates.sort()
    return round(rates[int(0.025 * iters)], 3), round(rates[int(0.975 * iters)], 3)


def run() -> dict:
    b = load()
    coords = b.coords()
    pts = make_points()
    save_points(pts)
    main = [p for p in pts if p["kind"] != "fringe"]
    fringe = [p for p in pts if p["kind"] == "fringe"]
    out: dict = {"seed": SEED, "points": {"a2": 6, "random": 100, "fringe": len(fringe)}, "scenarios": {}}
    causes: Counter = Counter()
    by_role: dict[str, Counter] = defaultdict(Counter)
    picks, drops = Counter(), Counter()
    imbalance = Counter()
    first_equity_scenario = "AM peak, normal weekdays (Sept 24, 25, 29, 30)"

    for sname, (days, h0) in SCENARIOS.items():
        loo = days[0] in LOO_DAYS
        models = ["hist", "oracle"] if loo else MODELS
        na: dict = {}
        for d in days:
            for m in models:
                if loo:
                    na[(d, m)] = _loo_need_actual(d, h0, m)
                else:
                    fc = forecast.forecast_window(datetime(2026, 9, d, h0), 3, "hist" if m == "oracle" else m)
                    na[(d, m)] = ((fc.actual() if m == "oracle" else fc.need()), fc.actual())
        res: dict = {}
        for model in models:
            for planner in ("value_per_minute", "nearest_first"):
                per_point: list[tuple[int, int]] = []
                tot = Counter()
                for group_name, group in (("main", main), ("fringe", fringe)):
                    g = Counter()
                    for p in group:
                        u_sum = m_sum = 0
                        for d in days:
                            need, actual = na[(d, model)]
                            start = (p["lat"], p["lng"])
                            plan = (
                                plan_value_per_minute(start, need, coords, MOVES, DEFAULT_MAX_WALK_KM)
                                if planner == "value_per_minute"
                                else plan_nearest_first(start, need, coords, MOVES)
                            )
                            u = count_useful(plan, actual)
                            u_sum += u
                            m_sum += len(plan)
                            g["plans"] += 1
                            g["empty_plans"] += not plan
                            g["short_plans"] += 0 < len(plan) < MOVES
                            g["useful"] += u
                            g["moves"] += len(plan)
                            g["minutes"] += sum(m.minutes for m in plan)
                            if group_name == "main" and planner == "value_per_minute" and model == "hist" and not loo:
                                causes.update(_classify(plan, actual))
                                for m in plan:
                                    ok = actual.get(m.pickup, 0) >= 1  # approximate per-endpoint role stats
                                    by_role[b.by_id[m.pickup]["role"]]["pickups"] += 1
                                    by_role[b.by_id[m.pickup]["role"]]["pickup_wrong"] += not ok
                                    if sname == first_equity_scenario:
                                        picks[m.pickup] += 1
                                        drops[m.dropoff] += 1
                        if group_name == "main":
                            per_point.append((u_sum, m_sum))
                    tot[group_name] = g
                g = tot["main"]
                lo, hi = _bootstrap(per_point)
                key = f"{model} / {planner}"
                res[key] = {
                    "plans": g["plans"],
                    "useful_rate": round(g["useful"] / g["moves"], 3) if g["moves"] else None,
                    "useful_rate_ci95": [lo, hi],
                    "mean_moves_per_plan": round(g["moves"] / g["plans"], 2),
                    "minutes_per_useful_move": round(g["minutes"] / g["useful"], 1) if g["useful"] else None,
                    "useful_per_plan": round(g["useful"] / g["plans"], 2),
                    "useful_per_hour": round(60 * g["useful"] / g["minutes"], 2) if g["minutes"] else None,
                    "empty_plan_share": round(g["empty_plans"] / g["plans"], 3),
                    "fringe_empty_plan_share": round(tot["fringe"]["empty_plans"] / tot["fringe"]["plans"], 3),
                    "fringe_useful_rate": round(tot["fringe"]["useful"] / tot["fringe"]["moves"], 3)
                    if tot["fringe"]["moves"] else None,
                }
        out["scenarios"][sname] = res

    # Equity: who gets served? (hist forecast, value-per-minute, normal weekday AM peak)
    days, h0 = SCENARIOS[first_equity_scenario]
    for d in days:
        for sid, v in forecast.forecast_window(datetime(2026, 9, d, h0), 3, "hist").actual().items():
            imbalance[sid] += abs(v)
    total_moves = sum(picks.values()) + sum(drops.values())
    total_imb = sum(imbalance.values())

    def region(sid: str) -> str:
        return "Hoboken (HB)" if sid.startswith("HB") else "Jersey City (JC)"

    shares: dict = {}
    for label, keyfn in (("region", region), ("role", lambda s: b.by_id[s]["role"])):
        agg_moves, agg_imb, agg_n = Counter(), Counter(), Counter()
        for sid in b.ids:
            k = keyfn(sid)
            agg_moves[k] += picks[sid] + drops[sid]
            agg_imb[k] += imbalance[sid]
            agg_n[k] += 1
        shares[label] = {
            k: {
                "stations": agg_n[k],
                "share_of_planned_moves": round(agg_moves[k] / total_moves, 3),
                "share_of_actual_imbalance": round(agg_imb[k] / total_imb, 3),
            }
            for k in agg_n
        }
    big_deficit = []
    for sid in b.ids:
        mean_actual = sum(forecast.forecast_window(datetime(2026, 9, d, h0), 3, "hist").actual()[sid] for d in days) / len(days)
        if mean_actual <= -5:
            big_deficit.append((sid, mean_actual))
    never_served = [(s, v) for s, v in big_deficit if drops[s] == 0]
    out["equity"] = {
        "scenario": first_equity_scenario,
        "shares": shares,
        "stations_with_mean_deficit_5_or_more": len(big_deficit),
        "of_which_never_chosen_as_dropoff": len(never_served),
        "never_served_examples": [
            {"station": b.by_id[s]["name"], "mean_actual_net": round(v, 1)}
            for s, v in sorted(never_served, key=lambda t: t[1])[:5]
        ],
    }
    out["failure_causes_value_per_minute_hist"] = dict(causes)
    out["pickup_forecast_miss_by_role"] = {
        role: {"pickups": c["pickups"], "share_without_real_surplus": round(c["pickup_wrong"] / c["pickups"], 3)}
        for role, c in by_role.items()
    }
    return out
