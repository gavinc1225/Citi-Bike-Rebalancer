"""Turns the live-data result files into markdown tables for the A3 report (so numbers never drift).

    cd backend && uv run python -m evaluation.make_tables
"""

from __future__ import annotations

import json

from app.constants import REPO_ROOT

RES = REPO_ROOT / "docs" / "a3" / "results"


def _load(name: str) -> dict:
    return json.loads((RES / f"{name}.json").read_text(encoding="utf-8"))


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.0f}%"


def build() -> str:
    b, e4 = _load("e2b_live_vs_flow_only"), _load("e4_live")
    out = ["**E2b. Flow-only need vs inventory-aware need on the latest live snapshot** "
           f"({b.get('snapshot_time_ny', 'n/a')} New York time, {b.get('stations_compared', 0)} stations, 3 h window)", "",
           "| Measure | Flow-only (A2 logic) | Inventory-aware (A3) |", "|---|---|---|",
           f"| Stations called surplus / overflow | {b.get('flow_only_surplus_stations')} | {b.get('live_overflow_stations')} |",
           f"| Stations called deficit / running empty | {b.get('flow_only_deficit_stations')} | {b.get('live_running_empty_stations')} |",
           f"| Surplus stations where the request exceeds the bikes actually present | {b.get('flow_only_asks_for_more_bikes_than_present')} | 0 (by construction) |",
           f"| Mean absolute difference in need (bikes) | {b.get('mean_abs_need_difference')} | |", ""]
    out += [f"**E4. Live stock prediction vs persistence** (status: **{e4.get('status')}**; "
            f"{e4.get('snapshots', 0)} snapshots over {e4.get('recorded_minutes', 0)} min, "
            f"{e4.get('first_snapshot_ny', '')} to {e4.get('last_snapshot_ny', '')} New York time; "
            f"median feed age {e4.get('feed_age_s', {}).get('median', 'n/a')} s)", ""]
    horizons = e4.get("horizons", {})
    if not any("mae_model_bikes" in h for h in horizons.values()):
        out += ["Not enough recorded history yet for any horizon. Re-run the logger and `run_eval` (see Section 8).", ""]
        return "\n".join(out)
    out += ["| Horizon | Station predictions | MAE: forecast + inventory | MAE: persistence | Skill vs persistence | Direction agreement | Corr. (observed change vs forecast flow) |",
            "|---|---|---|---|---|---|---|"]
    for name, h in horizons.items():
        if "mae_model_bikes" not in h:
            out.append(f"| {name} | {h.get('status', 'n/a')} | | | | | |")
            continue
        out.append(f"| {name} | {h['station_predictions']} ({h['pairs_of_snapshots']} snapshot pairs) | {h['mae_model_bikes']} | "
                   f"{h['mae_persistence_bikes']} | {h['skill_vs_persistence']} | {_pct(h['direction_agreement_when_moving'])} "
                   f"(n={h['direction_samples']}) | {h['corr_observed_change_vs_forecast_net']} |")
    out += ["", "| Horizon | Alert | Forecast + inventory: precision / recall (TP, FP, FN) | Persistence: precision / recall (TP, FP, FN) |", "|---|---|---|---|"]
    for name, h in horizons.items():
        for kind, who in h.get("alerts", {}).items():
            def cell(d: dict) -> str:
                p = "n/a" if d["precision"] is None else d["precision"]
                r = "n/a" if d["recall"] is None else d["recall"]
                return f"{p} / {r} ({d['tp']}, {d['fp']}, {d['fn']})"
            out.append(f"| {name} | will be {kind} | {cell(who['model'])} | {cell(who['persist'])} |")
    out.append("")
    return "\n".join(out)


def main() -> None:
    (RES / "live_tables.md").write_text(build(), encoding="utf-8")
    print("wrote", RES / "live_tables.md")


if __name__ == "__main__":
    main()
