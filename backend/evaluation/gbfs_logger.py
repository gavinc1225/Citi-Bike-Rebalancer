"""Records Citi Bike GBFS station_status for our 108 JC/HB stations at a fixed interval.

Usage (from backend/):  uv run python -m evaluation.gbfs_logger --minutes 240 --every 300
Appends one JSON line per poll to docs/a3/data/gbfs_snapshots.jsonl. Reads only the public feed.
"""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from datetime import datetime, timezone

from app.constants import REPO_ROOT
from app.data import load

INFO_URL = "https://gbfs.lyft.com/gbfs/2.3/bkn/en/station_information.json"
STATUS_URL = "https://gbfs.lyft.com/gbfs/2.3/bkn/en/station_status.json"
OUT = REPO_ROOT / "docs" / "a3" / "data" / "gbfs_snapshots.jsonl"


def fetch(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.load(r)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=240)
    ap.add_argument("--every", type=int, default=300, help="seconds between polls")
    args = ap.parse_args()

    ours = set(load().ids)
    info = fetch(INFO_URL)["data"]["stations"]
    uuid_to_short = {s["station_id"]: s["short_name"] for s in info if s.get("short_name") in ours}
    capacity = {s["short_name"]: s.get("capacity") for s in info if s.get("short_name") in ours}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    print(f"matched {len(uuid_to_short)}/{len(ours)} stations; writing {OUT}")

    deadline = time.time() + args.minutes * 60
    while True:
        try:
            feed = fetch(STATUS_URL)
            stations = {}
            for s in feed["data"]["stations"]:
                short = uuid_to_short.get(s["station_id"])
                if short:
                    stations[short] = {
                        "bikes": s.get("num_bikes_available"),
                        "ebikes": s.get("num_ebikes_available"),
                        "docks": s.get("num_docks_available"),
                        "bikes_disabled": s.get("num_bikes_disabled"),
                        "docks_disabled": s.get("num_docks_disabled"),
                        "renting": s.get("is_renting"),
                        "returning": s.get("is_returning"),
                        "installed": s.get("is_installed"),
                        "last_reported": s.get("last_reported"),
                        "capacity": capacity.get(short),
                    }
            row = {
                "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "last_updated": feed.get("last_updated"),
                "stations": stations,
            }
            with OUT.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, separators=(",", ":")) + "\n")
            print(f"{row['fetched_at']} feed {row['last_updated']} stations {len(stations)}", flush=True)
        except Exception as exc:  # keep logging through transient network errors
            print(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} error: {exc}", flush=True)
        if time.time() + args.every > deadline:
            break
        time.sleep(args.every)


if __name__ == "__main__":
    main()
