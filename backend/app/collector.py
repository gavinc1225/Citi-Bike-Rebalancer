"""Live collector: polls the GBFS feed and stores every new update in data/live.sqlite.

    cd backend && uv run python -m app.collector [--minutes 480] [--import-jsonl ../docs/a3/data/gbfs_snapshots.jsonl]

Never polls faster than the feed's ttl (60 s), retries with exponential backoff, skips an update that is already
stored, and never crashes if the feed is down.
"""

from __future__ import annotations

import argparse
import time
from datetime import datetime
from pathlib import Path

from app import live, store
from app.config import cfg


def collect_once(con, now: float | None = None) -> str:
    try:
        snap = live.get_snapshot(now)
    except live.FeedUnavailable as exc:
        return f"feed unavailable: {exc}"
    fresh = store.write_snapshot(con, snap.last_updated, int(snap.fetched_at), snap.stations)
    blocked = sum(1 for s in snap.stations.values() if s.blocked)
    return f"{'stored' if fresh else 'unchanged'} update {snap.last_updated} ({len(snap.stations)} stations, {blocked} blocked, feed {snap.feed_age_s:.0f} s old)"


def run(minutes: float | None, every: int) -> None:
    every = max(every, cfg().live.poll_seconds)  # never faster than the feed's ttl
    con = store.connect()
    deadline = time.time() + minutes * 60 if minutes else None
    delay, failures = every, 0
    while deadline is None or time.time() < deadline:
        msg = collect_once(con)
        failures = failures + 1 if msg.startswith("feed unavailable") else 0
        delay = min(every * (2 ** failures), 15 * 60) if failures else every  # exponential backoff while the feed is down
        print(f"{datetime.now():%H:%M:%S} {msg}", flush=True)
        time.sleep(delay)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=None, help="stop after this long (default: run until stopped)")
    ap.add_argument("--every", type=int, default=cfg().live.poll_seconds)
    ap.add_argument("--import-jsonl", type=Path, help="load recordings made by evaluation/gbfs_logger.py first")
    args = ap.parse_args()
    if args.import_jsonl:
        n = store.import_jsonl(store.connect(), args.import_jsonl)
        print(f"imported {n} recorded updates from {args.import_jsonl}")
    run(args.minutes, args.every)


if __name__ == "__main__":
    main()
