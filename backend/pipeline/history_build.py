"""Newest trip month -> 15-minute history profiles for the station state engine.

    cd backend && uv run python -m pipeline.history_build [--offline] [--source path/to/file.zip]

Writes backend/app/runtime_data/history.json.gz (read by the API with the standard library + numpy) and
artifacts/history_meta.json. Rates are expected trips per 15 minutes, per station x day type x time of day.
"""

from __future__ import annotations

import argparse
import gzip
import json
from calendar import monthrange
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.cluster import KMeans

from app import config
from app.constants import ARTIFACTS, DATA_CSV, KMEANS_N_INIT, KMEANS_SEED, REPO_ROOT, SYSTEM_PREFIXES
from pipeline import trips_source

HISTORY_PATH = Path(__file__).resolve().parents[1] / "app" / "runtime_data" / "history.json.gz"
BINS = 96  # 15-minute bins per day
ACTIVITY_INTERVALS = (60, 120, 300)  # seconds: collector intervals the expected-activity statistic is built for
DAY_TYPES = ("weekday", "offday")
ROLE_NAMES = ("Commuter hub", "Residential source", "Mixed")


def _month_of(trips: pd.DataFrame) -> tuple[int, int]:
    p = trips["started_at"].dt.to_period("M").mode().iloc[0]
    return p.year, p.month


def _trimmed_mean(x: np.ndarray, trim: int) -> np.ndarray:
    """Mean over axis 1 after dropping the `trim` highest and lowest days per bin (plain mean if too few days)."""
    n = x.shape[1]
    if n < 5 or n - 2 * trim < 1:
        return x.mean(axis=1)
    return np.sort(x, axis=1)[:, trim : n - trim].mean(axis=1)


def _roles(dep: np.ndarray, arr: np.ndarray) -> list[str]:
    """k-means (k=3) on each station's weekday 24 h net-flow curve / its L1 norm, as in A2."""
    net = (arr - dep).reshape(dep.shape[0], 24, 4).sum(axis=2)
    norm = np.abs(net).sum(axis=1, keepdims=True)
    norm[norm == 0] = 1.0
    labels = KMeans(n_clusters=3, n_init=KMEANS_N_INIT, random_state=KMEANS_SEED).fit_predict(net / norm)
    morning = net[:, 7:10].sum(axis=1)
    by_cluster = sorted(range(3), key=lambda c: morning[labels == c].mean())
    names = {by_cluster[2]: ROLE_NAMES[0], by_cluster[0]: ROLE_NAMES[1], by_cluster[1]: ROLE_NAMES[2]}
    return [names[int(c)] for c in labels]


def build_history(trips: pd.DataFrame, source: str) -> dict:
    cfg = config.cfg()
    year, month = _month_of(trips)
    first, last = date(year, month, 1), date(year, month, monthrange(year, month)[1])
    start, end_excl = pd.Timestamp(first), pd.Timestamp(last + timedelta(days=1))
    t = trips[(trips["started_at"] >= start) & (trips["started_at"] < end_excl)].copy()

    sid_start = t["start_station_id"].astype(str)
    sid_end = t["end_station_id"].astype("string")
    in_end = sid_end.str.startswith(SYSTEM_PREFIXES, na=False)
    ids = sorted(set(sid_start[sid_start.str.startswith(SYSTEM_PREFIXES)]) | set(sid_end[in_end].dropna()))
    index = {s: i for i, s in enumerate(ids)}
    days = [first + timedelta(days=i) for i in range((last - first).days + 1)]
    dindex = {d: i for i, d in enumerate(days)}
    S, D = len(ids), len(days)

    # Events: departures at started_at, arrivals (in-system only) at ended_at, both inside the month.
    dep_t = t[sid_start.isin(index)]
    arr_t = t[in_end.fillna(False) & (t["ended_at"] >= start) & (t["ended_at"] < end_excl)]

    def events(frame: pd.DataFrame, col: str, ids_col: pd.Series) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        ts = frame[col]
        si = ids_col.map(index).to_numpy(dtype=int)
        di = ts.dt.normalize().dt.date.map(dindex).to_numpy(dtype=int)
        sec = (ts.dt.hour * 3600 + ts.dt.minute * 60 + ts.dt.second).to_numpy(dtype=int)
        return si, di, sec

    d_s, d_d, d_sec = events(dep_t, "started_at", sid_start[dep_t.index])
    a_s, a_d, a_sec = events(arr_t, "ended_at", sid_end[arr_t.index].astype(str))

    dep = np.zeros((S, D, BINS))
    arr = np.zeros((S, D, BINS))
    np.add.at(dep, (d_s, d_d, d_sec // 900), 1)
    np.add.at(arr, (a_s, a_d, a_sec // 900), 1)

    types = {dt: [i for i, d in enumerate(days) if config.day_type(d) == dt] for dt in DAY_TYPES}
    n_days = {dt: len(ix) for dt, ix in types.items()}

    rates: dict[str, dict] = {}
    raw_rates: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for dt, ix in types.items():
        if not ix:
            raw_rates[dt] = (np.zeros((S, BINS)), np.zeros((S, BINS)))
            continue
        raw_rates[dt] = (_trimmed_mean(dep[:, ix, :], cfg.history.trim_days), _trimmed_mean(arr[:, ix, :], cfg.history.trim_days))

    roles = _roles(*raw_rates["weekday"]) if n_days["weekday"] else ["Mixed"] * S
    role_ix = {r: [i for i, x in enumerate(roles) if x == r] for r in ROLE_NAMES}
    m = cfg.history.shrink_m
    for dt in DAY_TYPES:
        sd, sa = raw_rates[dt]
        n = n_days[dt]
        out = {}
        for key, station in (("dep", sd), ("arr", sa)):
            shrunk = station.copy()
            for r, members in role_ix.items():
                if members:
                    group = station[members].mean(axis=0)
                    # Evidence = trips actually observed in this bin over the month (days x mean rate). A busy
                    # station keeps its own rate; a thin or new one leans on its role group. (Weighting by *days*
                    # instead would pull every station about 19% toward its group, hubs included.)
                    events = n * station[members]
                    shrunk[members] = (events * station[members] + m * group) / (events + m) if n else group
            out[key] = np.round(shrunk, 4).tolist()
        rates[dt] = {**out, "n_days": n}

    # Expected activity: sum of |net change per interval| through the day, for each collector interval length.
    activity: dict[str, dict] = {}
    all_s = np.concatenate([d_s, a_s])
    all_d = np.concatenate([d_d, a_d])
    all_sec = np.concatenate([d_sec, a_sec])
    sign = np.concatenate([-np.ones(len(d_s)), np.ones(len(a_s))])
    for L in ACTIVITY_INTERVALS:
        bucket = all_sec // L
        key = (all_s * D + all_d) * (86400 // L + 1) + bucket
        order = np.argsort(key, kind="stable")
        uk, start_ix = np.unique(key[order], return_index=True)
        net = np.add.reduceat(sign[order], start_ix)
        sd_idx = uk // (86400 // L + 1)
        b = uk % (86400 // L + 1)
        per_bin = np.zeros((S, D, BINS))
        np.add.at(per_bin, (sd_idx // D, sd_idx % D, np.minimum((b * L) // 900, BINS - 1)), np.abs(net))
        cum = np.concatenate([np.zeros((S, D, 1)), per_bin.cumsum(axis=2)], axis=2)  # value at each bin boundary
        activity[str(L)] = {
            dt: np.round(cum[:, types[dt], :].mean(axis=1), 3).tolist() if types[dt] else np.zeros((S, BINS + 1)).tolist()
            for dt in DAY_TYPES
        }

    names = t.groupby("start_station_id")["start_station_name"].agg(lambda s: s.mode().iat[0])
    lat = t.groupby("start_station_id")["start_lat"].median()
    lng = t.groupby("start_station_id")["start_lng"].median()
    totals = sid_start.value_counts()
    stations = [
        {
            "id": s, "name": names.get(s, s), "lat": round(float(lat.get(s, 0.0)), 6), "lng": round(float(lng.get(s, 0.0)), 6),
            "role": roles[index[s]], "total_departures": int(totals.get(s, 0)),
        }
        for s in ids
    ]
    missing_end = int(sid_end.isna().sum())
    other_system = int((sid_end.notna() & ~in_end).sum())
    flagged = {d.isoformat(): config.flag_only_days()[d] for d in days if d in config.flag_only_days()}
    used_holidays = {d.isoformat(): config.holidays()[d] for d in days if d in config.holidays()}
    meta = {
        "source_file": source, "month": f"{year}-{month:02d}", "trips": int(len(t)), "stations": S,
        "day_counts": n_days, "holidays_used": used_holidays, "flagged_days": flagged,
        "trips_without_end_station": missing_end, "trips_ending_outside_jc_hb": other_system,
        "ebike_share": round(float((t["rideable_type"] == "electric_bike").mean()), 3),
        "built_with": {"shrink_m": m, "trim_days": cfg.history.trim_days, "bins": BINS},
        "typical_full_day_activity": {
            L: {dt: round(float(np.array(activity[L][dt])[:, -1].sum()), 1) for dt in DAY_TYPES} for L in activity
        },
    }
    return {"meta": meta, "stations": stations, "rates": rates, "activity": activity}


def write_history(history: dict) -> None:
    HISTORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(history, separators=(",", ":")).encode()
    with open(HISTORY_PATH, "wb") as f, gzip.GzipFile(fileobj=f, mode="wb", mtime=0) as gz:
        gz.write(raw)
    ARTIFACTS.mkdir(exist_ok=True)
    (ARTIFACTS / "history_meta.json").write_text(json.dumps(history["meta"], indent=1), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="do not contact S3; use the newest file on disk")
    ap.add_argument("--source", type=Path, help="build from this file instead of discovering the newest")
    args = ap.parse_args()
    data_dir = REPO_ROOT / "data"
    if args.source:
        path, trips, note = args.source, trips_source.extract_trips(args.source), "explicit --source"
    else:
        try:
            path, trips, note = trips_source.load_newest(data_dir, offline=args.offline)
        except FileNotFoundError:
            path, trips, note = DATA_CSV, trips_source.extract_trips(DATA_CSV), "fallback September file"
    history = build_history(trips, path.name)
    write_history(history)
    m = history["meta"]
    print(f"{note}: {path.name} -> month {m['month']}, {m['trips']:,} trips, {m['stations']} stations, "
          f"days {m['day_counts']}, no-end {m['trips_without_end_station']}, outside JC/HB {m['trips_ending_outside_jc_hb']}")
    print(f"wrote {HISTORY_PATH} ({HISTORY_PATH.stat().st_size / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
