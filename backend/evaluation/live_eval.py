"""E4 live stock prediction vs persistence, from recorded GBFS snapshots (preliminary: hours, not weeks).

Question: does "current bikes + forecast net flow" predict station stock h minutes ahead better than
"nothing changes" (persistence)? Note that observed stock changes also include Citi Bike's own
rebalancing trucks and riders' bike moves we cannot see, which our flow forecast does not model.
"""

from __future__ import annotations

import json
import math
import statistics as st
from datetime import datetime, timedelta

from app import forecast
from app.constants import LABEL_THRESHOLD, REPO_ROOT, is_offday
from app.data import load

SNAPSHOTS = REPO_ROOT / "docs" / "a3" / "data" / "gbfs_snapshots.jsonl"
HORIZONS_MIN = (30, 60)
EMPTY_AT = 2  # "empty" = 2 or fewer bikes; "full" = 2 or fewer free docks


def _hist_net_between(sid: str, t0: datetime, t1: datetime) -> float:
    """Average-demand net flow between two NY wall-clock times (partial hours weighted by overlap)."""
    b = load()
    total, cur = 0.0, t0
    while cur < t1:
        hour_start = cur.replace(minute=0, second=0, microsecond=0)
        end = min(t1, hour_start + timedelta(hours=1))
        frac = (end - cur).total_seconds() / 3600
        total += frac * b.hist[sid][int(is_offday(cur.date()))][cur.hour][2]
        cur = end
    return total


def _load_rows() -> list[dict]:
    if not SNAPSHOTS.exists():
        return []
    with SNAPSHOTS.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    for r in rows:
        r["_t"] = datetime.fromisoformat(r["fetched_at"]).astimezone(forecast.NY).replace(tzinfo=None)
    return rows


def _age(row: dict) -> float:
    return datetime.fromisoformat(row["fetched_at"]).timestamp() - row["last_updated"]


def _prf(tp: int, fp: int, fn: int) -> dict:
    return {
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(tp / (tp + fp), 3) if tp + fp else None,
        "recall": round(tp / (tp + fn), 3) if tp + fn else None,
    }


def run() -> dict:
    rows = _load_rows()
    if len(rows) < 3:
        return {"status": "insufficient data", "snapshots": len(rows)}
    span_min = (rows[-1]["_t"] - rows[0]["_t"]).total_seconds() / 60
    out: dict = {
        "status": "preliminary",
        "snapshots": len(rows),
        "recorded_minutes": round(span_min),
        "first_snapshot_ny": rows[0]["_t"].isoformat(timespec="minutes"),
        "last_snapshot_ny": rows[-1]["_t"].isoformat(timespec="minutes"),
        "feed_age_s": {
            "median": st.median(_age(r) for r in rows),
            "max": max(_age(r) for r in rows),
        },
        "horizons": {},
    }
    ids = load().ids
    for H in HORIZONS_MIN:
        pairs = []
        for i, a in enumerate(rows):
            target = a["_t"] + timedelta(minutes=H)
            j = min(range(i + 1, len(rows)), key=lambda k: abs((rows[k]["_t"] - target).total_seconds()), default=None)
            if j is not None and abs((rows[j]["_t"] - target).total_seconds()) <= 150:
                pairs.append((a, rows[j]))
        if not pairs:
            out["horizons"][f"{H} min"] = {"status": f"need more than {H} min of recordings", "pairs": 0}
            continue
        e_model, e_persist = [], []
        alert = {"empty": {"model": [0, 0, 0], "persist": [0, 0, 0]}, "full": {"model": [0, 0, 0], "persist": [0, 0, 0]}}
        sign_agree = sign_total = 0
        deltas, nets = [], []
        for a, c in pairs:
            for sid in ids:
                sa, sc = a["stations"].get(sid), c["stations"].get(sid)
                if not sa or not sc or sa.get("bikes") is None or sc.get("bikes") is None or not sa.get("capacity"):
                    continue
                if not (sa.get("renting") and sa.get("returning") and sc.get("renting") and sc.get("returning")):
                    continue
                cap = sa["capacity"]
                net = _hist_net_between(sid, a["_t"], c["_t"])
                pred = min(max(sa["bikes"] + net, 0), cap)
                e_model.append(abs(pred - sc["bikes"]))
                e_persist.append(abs(sa["bikes"] - sc["bikes"]))
                delta = sc["bikes"] - sa["bikes"]
                deltas.append(delta)
                nets.append(net)
                if abs(delta) >= 2 and abs(net) >= 1:
                    sign_total += 1
                    sign_agree += (delta > 0) == (net > 0)
                for kind, truth, m_pred, p_pred in (
                    ("empty", sc["bikes"] <= EMPTY_AT, pred < LABEL_THRESHOLD, sa["bikes"] <= EMPTY_AT),
                    ("full", cap - sc["bikes"] <= EMPTY_AT, cap - pred < LABEL_THRESHOLD, cap - sa["bikes"] <= EMPTY_AT),
                ):
                    for who, flag in (("model", m_pred), ("persist", p_pred)):
                        tp, fp, fn = alert[kind][who]
                        alert[kind][who] = [tp + (flag and truth), fp + (flag and not truth), fn + (not flag and truth)]
        mae_m, mae_p = st.mean(e_model), st.mean(e_persist)
        corr = None
        if len(deltas) > 2 and st.pstdev(deltas) > 0 and st.pstdev(nets) > 0:
            md, mn = st.mean(deltas), st.mean(nets)
            corr = sum((d - md) * (n - mn) for d, n in zip(deltas, nets)) / (len(deltas) * st.pstdev(deltas) * st.pstdev(nets))
        out["horizons"][f"{H} min"] = {
            "pairs_of_snapshots": len(pairs),
            "station_predictions": len(e_model),
            "mae_model_bikes": round(mae_m, 3),
            "mae_persistence_bikes": round(mae_p, 3),
            "skill_vs_persistence": round(1 - mae_m / mae_p, 3) if mae_p else None,
            "alerts": {k: {w: _prf(*v) for w, v in d.items()} for k, d in alert.items()},
            "direction_agreement_when_moving": round(sign_agree / sign_total, 3) if sign_total else None,
            "direction_samples": sign_total,
            "corr_observed_change_vs_forecast_net": round(corr, 3) if corr is not None and not math.isnan(corr) else None,
            "mean_abs_observed_change": round(st.mean(abs(d) for d in deltas), 3),
            "mean_abs_forecast_net": round(st.mean(abs(n) for n in nets), 3),
        }
    return out
