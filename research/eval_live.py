"""Evaluation of the station state engine -> reports/eval_live.md and reports/eval_live.json.

    cd backend && PYTHONPATH=. uv run python ../research/eval_live.py

EQ11 (newest month): re-runs the history / last-2-days / history x pace test on the newest trip month, holding
  out its last 2 days. Needs only the trip file in data/raw (no network).
Feed audit summary: share of station-snapshots per check code and operator moves per day, from data/live.sqlite.
EQ9 (empty/full alerts) and EQ10 (whole-day impact of the morning plan) need at least MIN_DAYS calendar days of
  recorded snapshots with the most recent 2 held out. With fewer, they are reported as "not enough data yet"
  and nothing is invented.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import config, store  # noqa: E402
from app.constants import REPO_ROOT, is_offday  # noqa: E402
from pipeline import trips_source  # noqa: E402

MIN_DAYS = 5
HELD_OUT_DAYS = 2
WINDOWS = {"09-12": 9, "12-15": 12, "15-18": 15, "18-21": 18}  # 3-hour windows; pace is read from 05:00 up to the start
OUT = REPO_ROOT / "reports"


def _flows(trips: pd.DataFrame, year: int, month: int):
    """Hourly departures/arrivals per station and day: dict[(station, day)] -> (dep[24], arr[24])."""
    sys_prefix = ("JC", "HB")
    s = trips["start_station_id"].astype(str)
    e = trips["end_station_id"].astype("string")
    dep = trips[s.str.startswith(sys_prefix)]
    arr = trips[e.str.startswith(sys_prefix, na=False)]
    out: dict = defaultdict(lambda: [np.zeros(24), np.zeros(24)])
    for col, frame, ids, k in (("started_at", dep, dep["start_station_id"].astype(str), 0),
                               ("ended_at", arr, arr["end_station_id"].astype(str), 1)):
        ts = frame[col]
        keep = (ts.dt.year == year) & (ts.dt.month == month)
        for sid, d, h in zip(ids[keep], ts[keep].dt.day, ts[keep].dt.hour):
            out[(sid, int(d))][k][int(h)] += 1
    return out


def eq11(trips: pd.DataFrame) -> dict:
    year, month = int(trips["started_at"].dt.year.mode()[0]), int(trips["started_at"].dt.month.mode()[0])
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    days = list(range(1, last + 1))
    test_days = days[-HELD_OUT_DAYS:]
    train_days = [d for d in days if d not in test_days]
    flows = _flows(trips, year, month)
    stations = sorted({k[0] for k in flows})
    zero = (np.zeros(24), np.zeros(24))

    def net(sid, d):
        dep, arr = flows.get((sid, d), zero)
        return arr - dep

    def activity(sid, d):
        dep, arr = flows.get((sid, d), zero)
        return dep + arr

    def off(d):
        return is_offday(date(year, month, d))

    results: dict = {}
    for d in test_days:
        kind = "offday" if off(d) else "weekday"
        same = [x for x in train_days if off(x) == off(d)]
        prev2 = [x for x in reversed([x for x in days if x < d and off(x) == off(d)])][:2]
        hist_act = {s: np.mean([activity(s, x) for x in same], axis=0) for s in stations}
        hist_net = {s: np.mean([net(s, x) for x in same], axis=0) for s in stations}
        tot_hist = np.sum([hist_act[s] for s in stations], axis=0)
        tot_today = np.sum([activity(s, d) for s in stations], axis=0)
        for label, h0 in WINDOWS.items():
            h1 = h0 + 3
            # pace: how today's system activity so far compares with a typical day (same prior as the engine)
            so_far_live, so_far_typ = tot_today[5:h0].sum(), tot_hist[5:h0].sum()
            c = config.cfg().pace.prior_fraction * tot_hist.sum()
            lo, hi = config.cfg().pace.clip_min, config.cfg().pace.clip_max
            pace = float(np.clip((so_far_live + c) / (so_far_typ + c), lo, hi))
            errs = {"history": [], "last_2_days": [], "history_x_pace": []}
            for s in stations:
                actual = net(s, d)[h0:h1].sum()
                errs["history"].append(abs(hist_net[s][h0:h1].sum() - actual))
                p2 = np.mean([net(s, x) for x in prev2], axis=0)[h0:h1].sum() if prev2 else 0.0
                errs["last_2_days"].append(abs(p2 - actual))
                errs["history_x_pace"].append(abs(hist_net[s][h0:h1].sum() * pace - actual))
            results[f"{year}-{month:02d}-{d:02d} {kind} {label}"] = {
                "pace": round(pace, 2), "stations": len(stations),
                **{f"mae_{k}": round(float(np.mean(v)), 3) for k, v in errs.items()},
            }
    return {"month": f"{year}-{month:02d}", "train_days": len(train_days), "test_days": test_days,
            "note": "MAE of 3-hour net flow (arrivals - departures) per station; lower is better", "results": results}


def feed_summary(con: sqlite3.Connection) -> dict:
    n = con.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
    updates = con.execute("SELECT COUNT(*), MIN(last_updated), MAX(last_updated) FROM feed_updates").fetchone()
    codes: Counter = Counter()
    for (flags,) in con.execute("SELECT flags FROM snapshots"):
        for code in filter(None, (flags or "").replace(";", ",").split(",")):
            codes[code.strip().split(":")[0]] += 1
    tz = ZoneInfo(config.cfg().timezone)
    moves: Counter = Counter()
    for (ts,) in con.execute("SELECT last_updated FROM operator_moves"):
        moves[datetime.fromtimestamp(ts, tz).date().isoformat()] += 1
    days = {datetime.fromtimestamp(t, tz).date() for (t,) in con.execute("SELECT last_updated FROM feed_updates")}
    return {
        "station_snapshots": n, "feed_updates": updates[0], "calendar_days_recorded": len(days),
        "hours_recorded": round((updates[2] - updates[1]) / 3600, 1) if updates[0] else 0,
        "share_by_check": {k: round(v / n, 4) for k, v in sorted(codes.items())} if n else {},
        "operator_moves_per_day": dict(sorted(moves.items())),
    }


def build() -> dict:
    path, trips, _ = trips_source.load_newest(REPO_ROOT / "data" / "raw", offline=True)
    report: dict = {"generated": datetime.now().isoformat(timespec="seconds"), "trip_file": path.name,
                    "eq11": eq11(trips)}
    con = store.connect()
    report["feed"] = feed_summary(con)
    have = report["feed"]["calendar_days_recorded"]
    pending = (f"Not enough data yet: {have} calendar day(s) of snapshots recorded "
               f"({report['feed']['hours_recorded']} h); needs at least {MIN_DAYS} with the last {HELD_OUT_DAYS} held out. "
               "Run `python -m app.collector` and re-run this script.")
    report["eq9"] = report["eq10"] = {"status": "pending", "reason": pending} if have < MIN_DAYS else {
        "status": "not implemented for >= 5 days yet",
        "reason": "Snapshots are sufficient but the replay harness has not been run; do not read this as a result."}
    return report


def markdown(r: dict) -> str:
    e = r["eq11"]
    f = r["feed"]
    lines = ["# Station state engine, live evaluation", "", f"Generated {r['generated']} from `{r['trip_file']}`.", "",
             f"## EQ11, forecast test on {e['month']}",
             f"Trained on {e['train_days']} days, last {len(e['test_days'])} days held out. {e['note']}.", "",
             "| Day / window | Pace | History | Last 2 days | History x pace |", "|---|---|---|---|---|"]
    for k, v in e["results"].items():
        lines.append(f"| {k} | {v['pace']} | {v['mae_history']} | {v['mae_last_2_days']} | {v['mae_history_x_pace']} |")
    lines += ["", "Reported per day type and window; two held-out days is a small sample, so read differences of a few hundredths as ties.", "",
              "## EQ9, empty/full alerts", r["eq9"]["reason"], "", "## EQ10, whole-day impact of the morning plan", r["eq10"]["reason"], "",
              "## Feed audit summary",
              f"{f['station_snapshots']} station-snapshots across {f['feed_updates']} feed updates, {f['hours_recorded']} h, {f['calendar_days_recorded']} calendar day(s).", "",
              "| Check | Share of station-snapshots |", "|---|---|"]
    lines += [f"| {k} | {v:.1%} |" for k, v in f["share_by_check"].items()] or ["| none | 0% |"]
    lines += ["", "Check flags are only stored by the engine's collector; snapshots imported from the earlier A3 logger carry none, so these shares understate how often checks fire until more collector days exist."]
    lines += ["", "| Day | Operator moves seen (>= 5 bikes) |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in f["operator_moves_per_day"].items()] or ["| none recorded | 0 |"]
    return "\n".join(lines) + "\n"


def main() -> None:
    r = build()
    OUT.mkdir(exist_ok=True)
    (OUT / "eval_live.json").write_text(json.dumps(r, indent=2), encoding="utf-8")
    (OUT / "eval_live.md").write_text(markdown(r), encoding="utf-8")
    print(markdown(r))


if __name__ == "__main__":
    main()
