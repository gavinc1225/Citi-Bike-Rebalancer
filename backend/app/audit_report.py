"""`make audit`: writes reports/feed_audit.md from the live feed (what the data checks found right now)."""

from __future__ import annotations

from datetime import datetime

from app import audit, clock, history, live
from app.constants import REPO_ROOT

OUT = REPO_ROOT / "reports" / "feed_audit.md"
MEANING = {
    "STALE": "station has not reported recently (blocked)", "NOT_RENTING": "not renting bikes (pickups blocked)",
    "NOT_RETURNING": "not accepting returns (drop-offs blocked)", "NOT_INSTALLED": "not installed (blocked)",
    "NO_CAPACITY": "no capacity listed (blocked)", "UNACCOUNTED_DOCKS": "docks not explained by bikes, free docks or out of service (warning)",
    "OVERFLOW": "more bikes than docks (warning)", "GLITCH": "impossible or jumping values (blocked, last good kept)",
    "NO_HISTORY": "new station without trip history (warning)", "MISSING_LIVE": "in trip history but missing from the feed (blocked)",
}


def build() -> str:
    snap = live.get_snapshot()
    h = history.load()
    counts = audit.summarize(snap.stations)
    lines = [
        "# Live feed audit", "",
        f"As of {clock.live_clock().label} ({clock.live_clock().iso}). Feed {snap.feed_age_s:.0f} s old. "
        f"{len(snap.stations)} JC/HB stations; history: {h.meta['month']} ({h.meta['source_file']}).", "",
        "| Check | Stations | Meaning |", "|---|---|---|",
        *[f"| {c} | {counts[c]} | {MEANING[c]} |" for c in audit.CODES], "", "## Stations with checks", "",
        "| Station | Check | Message |", "|---|---|---|",
    ]
    for sid, st in sorted(snap.stations.items()):
        for c in st.checks:
            lines.append(f"| {sid} {st.name} | {c.code} ({c.severity}) | {c.message} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(build(), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
