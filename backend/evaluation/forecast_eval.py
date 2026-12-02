"""E1 forecast accuracy by slice, E2 capacity-blindness of flow-only need.

Temporal split: hist-mean and GBM only ever saw Sept 2-23 (GBM trains on Sept 8-23); every number
here is on Sept 24-30, which neither model saw. Errors are per station x window, in bikes.
"""

from __future__ import annotations

import json
import statistics as st
from datetime import date, datetime

from app import forecast
from app.constants import REPO_ROOT, is_offday
from app.data import load

SNAPSHOTS = REPO_ROOT / "docs" / "a3" / "data" / "gbfs_snapshots.jsonl"
TEST_DAYS = [24, 25, 26, 27, 28, 29, 30]
WEEKDAYS = [24, 25, 28, 29, 30]
OFFDAYS = [26, 27]
SHOCK = [26, 27, 28]  # the unexplained demand drop
NORMAL = [24, 25, 29, 30]
WINDOWS = {"AM peak 7-10": (7, 3), "Midday 10-13": (10, 3), "PM peak 17-20": (17, 3)}


def _records(w0: int, n: int) -> list[dict]:
    """One record per station x test day for hours [w0, w0+n): actual, hist, gbm, zero net flow."""
    b = load()
    out = []
    for sid in b.ids:
        for d in TEST_DAYS:
            off = int(is_offday(date(2026, 9, d)))
            base = (d - 1) * 24
            actual = sum(b.arr[sid][base + h] - b.dep[sid][base + h] for h in range(w0, w0 + n))
            hist = sum(b.hist[sid][off][h][2] for h in range(w0, w0 + n))
            gi = b.gbm_index(datetime(2026, 9, d, w0))
            gbm = sum(b.gbm[sid][gi + k][2] for k in range(n))
            out.append({"sid": sid, "day": d, "actual": actual, "hist": hist, "gbm": gbm, "zero": 0.0})
    return out


def _summ(rows: list[dict]) -> dict:
    n = len(rows)
    res = {"n": n}
    for m in ("zero", "hist", "gbm"):
        errs = [r[m] - r["actual"] for r in rows]
        res[m] = {"mae": round(sum(abs(e) for e in errs) / n, 2), "bias": round(sum(errs) / n, 2)}
    res["mean_abs_actual"] = round(sum(abs(r["actual"]) for r in rows) / n, 2)
    return res


def e1_forecast_accuracy() -> dict:
    b = load()
    out: dict = {"windows": {}, "slices": {}, "hub_volume": {}, "worst": []}
    for name, (w0, n) in WINDOWS.items():
        recs = _records(w0, n)
        out["windows"][name] = {
            "weekdays": _summ([r for r in recs if r["day"] in WEEKDAYS]),
            "offdays": _summ([r for r in recs if r["day"] in OFFDAYS]),
            "normal_days": _summ([r for r in recs if r["day"] in NORMAL]),
            "shock_days_26_28": _summ([r for r in recs if r["day"] in SHOCK]),
        }
    # Every aligned 3 h window of the day, all stations, test days.
    allrecs = [r for w0 in range(0, 24, 3) for r in _records(w0, 3)]
    out["slices"]["all_3h_windows_all_test_days"] = _summ(allrecs)
    out["slices"]["all_3h_windows_normal_days"] = _summ([r for r in allrecs if r["day"] in NORMAL])
    out["slices"]["all_3h_windows_shock_days"] = _summ([r for r in allrecs if r["day"] in SHOCK])

    # Volume: do the biggest stations carry most of the error? (AM peak, weekdays)
    peak = [r for r in _records(7, 3) if r["day"] in WEEKDAYS]
    dep = {s["id"]: s["total_departures"] for s in b.stations}
    order = sorted(b.ids, key=lambda s: dep[s])
    third = len(order) // 3
    tiers = {"low-volume third": order[:third], "mid-volume third": order[third : 2 * third], "high-volume third": order[2 * third :]}
    for tier, ids in tiers.items():
        rows = [r for r in peak if r["sid"] in set(ids)]
        s = _summ(rows)
        out["hub_volume"][tier] = {
            "stations": len(ids),
            "hist_mae": s["hist"]["mae"],
            "gbm_mae": s["gbm"]["mae"],
            "mean_abs_actual": s["mean_abs_actual"],
            "relative_hist_error": round(s["hist"]["mae"] / s["mean_abs_actual"], 2) if s["mean_abs_actual"] else None,
        }
    worst = sorted(peak, key=lambda r: -abs(r["hist"] - r["actual"]))[:8]
    out["worst"] = [
        {
            "station": b.by_id[r["sid"]]["name"],
            "role": b.by_id[r["sid"]]["role"],
            "date": f"2026-09-{r['day']:02d}",
            "forecast": round(r["hist"], 1),
            "actual": r["actual"],
            "error": round(r["hist"] - r["actual"], 1),
        }
        for r in worst
    ]
    # Does the forecast systematically over-predict extremes? (shrinkage check on big actual swings)
    big = [r for r in peak if abs(r["actual"]) >= 15]
    if big:
        out["extremes_weekday_am"] = {
            "n": len(big),
            "mean_abs_actual": round(sum(abs(r["actual"]) for r in big) / len(big), 1),
            "hist_mae": round(sum(abs(r["hist"] - r["actual"]) for r in big) / len(big), 1),
            "hist_signed_ratio": round(sum(abs(r["hist"]) for r in big) / sum(abs(r["actual"]) for r in big), 2),
        }
    return out


def _capacities() -> dict[str, int]:
    if SNAPSHOTS.exists():
        with SNAPSHOTS.open(encoding="utf-8") as f:
            first = json.loads(f.readline())
        return {sid: s["capacity"] for sid, s in first["stations"].items() if s.get("capacity")}
    from app import live

    info = live.fetch_json(live.INFO_URL)["data"]["stations"]
    ours = set(load().ids)
    return {s["short_name"]: int(s["capacity"]) for s in info if s.get("short_name") in ours}


def e2_capacity_blind() -> dict:
    """How often would flow-only need (the Sept-replay logic) ask for more bikes than a station can hold?"""
    b = load()
    cap = _capacities()
    out: dict = {"stations_with_capacity": len(cap)}
    for name, off, w0, n in [("weekday AM peak 7-10", 0, 7, 3), ("weekday PM peak 17-20", 0, 17, 3), ("off-day midday 10-13", 1, 10, 3)]:
        rows = []
        for sid in b.ids:
            if sid not in cap:
                continue
            net = sum(b.hist[sid][off][h][2] for h in range(w0, w0 + n))
            rows.append((sid, net, cap[sid]))
        over = [(sid, net, c) for sid, net, c in rows if abs(net) > c]
        out[name] = {
            "stations": len(rows),
            "abs_net_exceeds_capacity": len(over),
            "share": round(len(over) / len(rows), 3),
            "worst": [
                {"station": b.by_id[sid]["name"], "forecast_net": round(net, 1), "capacity": c}
                for sid, net, c in sorted(over, key=lambda t: -abs(t[1]) / t[2])[:5]
            ],
        }
    return out


def live_vs_flow_only() -> dict:
    """Compare inventory-aware need with flow-only need on the latest recorded live snapshot."""
    if not SNAPSHOTS.exists():
        return {"status": "no snapshots recorded yet"}
    with SNAPSHOTS.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    snap = rows[-1]
    when = datetime.fromisoformat(snap["fetched_at"]).astimezone(forecast.NY).replace(tzinfo=None)
    weighted = forecast._weighted_hours(when, 3)  # noqa: SLF001 (reuse the exact production weighting)
    b = load()
    diffs, capped, flow_pos, live_pos, flow_neg, live_neg = [], 0, 0, 0, 0, 0
    for sid in b.ids:
        s = snap["stations"].get(sid)
        if not s or s.get("capacity") is None or s.get("bikes") is None:
            continue
        net = sum(w * b.hist[sid][int(is_offday(h.date()))][h.hour][2] for h, w in weighted)
        flow = int(round(net))
        livn = forecast.live_need(s["bikes"], s["docks"], s["capacity"], net)
        diffs.append(abs(flow - livn))
        if flow > 0:
            flow_pos += 1
            capped += flow > s["bikes"]  # flow-only would ask to pick up more bikes than are there
        flow_neg += flow < 0
        live_pos += livn > 0
        live_neg += livn < 0
    return {
        "snapshot_time_ny": when.isoformat(timespec="minutes"),
        "stations_compared": len(diffs),
        "flow_only_surplus_stations": flow_pos,
        "live_overflow_stations": live_pos,
        "flow_only_deficit_stations": flow_neg,
        "live_running_empty_stations": live_neg,
        "flow_only_asks_for_more_bikes_than_present": int(capped),
        "mean_abs_need_difference": round(st.mean(diffs), 2) if diffs else None,
    }
