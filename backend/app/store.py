"""SQLite store of live snapshots (data/live.sqlite): one row per station per feed update.

Used by the collector (`python -m app.collector`) and by the pace estimate. A serverless deployment has no
persistent disk, so there the store is simply absent and pace stays at 1.0 ("typical").
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from app.audit import LiveStation
from app.constants import REPO_ROOT

DB_PATH = REPO_ROOT / "data" / "live.sqlite"

SCHEMA = """
CREATE TABLE IF NOT EXISTS feed_updates (last_updated INTEGER PRIMARY KEY, fetched_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS snapshots (
  last_updated INTEGER NOT NULL, station TEXT NOT NULL,
  bikes INTEGER, ebikes INTEGER, bikes_disabled INTEGER, docks INTEGER, docks_disabled INTEGER, capacity INTEGER,
  is_installed INTEGER, is_renting INTEGER, is_returning INTEGER, last_reported INTEGER, flags TEXT,
  PRIMARY KEY (last_updated, station)
);
CREATE TABLE IF NOT EXISTS operator_moves (
  last_updated INTEGER NOT NULL, station TEXT NOT NULL, delta INTEGER NOT NULL, PRIMARY KEY (last_updated, station)
);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    p = path or DB_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p)
    con.executescript(SCHEMA)
    return con


def write_snapshot(con: sqlite3.Connection, last_updated: int, fetched_at: int, stations: dict[str, LiveStation]) -> bool:
    """Store one feed update. Returns False (and writes nothing) if this update is already stored."""
    if con.execute("SELECT 1 FROM feed_updates WHERE last_updated = ?", (last_updated,)).fetchone():
        return False
    con.execute("INSERT INTO feed_updates VALUES (?, ?)", (last_updated, fetched_at))
    con.executemany(
        "INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (last_updated, s.id, s.bikes, s.ebikes, s.bikes_disabled, s.docks, s.docks_disabled, s.capacity,
             int(s.installed), int(s.renting), int(s.returning), s.last_reported, ",".join(c.code for c in s.checks))
            for s in stations.values()
        ],
    )
    con.commit()
    return True


def log_operator_move(con: sqlite3.Connection, last_updated: int, station: str, delta: int) -> None:
    con.execute("INSERT OR REPLACE INTO operator_moves VALUES (?,?,?)", (last_updated, station, delta))
    con.commit()


def updates_between(con: sqlite3.Connection, start_epoch: int, end_epoch: int) -> list[int]:
    rows = con.execute("SELECT last_updated FROM feed_updates WHERE last_updated BETWEEN ? AND ? ORDER BY 1", (start_epoch, end_epoch))
    return [r[0] for r in rows]


def series(con: sqlite3.Connection, station: str, start_epoch: int, end_epoch: int) -> list[tuple[int, int, int, str]]:
    """(last_updated, bikes_available, bikes_disabled, flags) for one station in a time range."""
    rows = con.execute(
        "SELECT last_updated, bikes, bikes_disabled, flags FROM snapshots WHERE station = ? AND last_updated BETWEEN ? AND ? ORDER BY 1",
        (station, start_epoch, end_epoch),
    )
    return [(r[0], r[1], r[2], r[3] or "") for r in rows]


def all_series(con: sqlite3.Connection, start_epoch: int, end_epoch: int) -> dict[str, list[tuple[int, int, int, str]]]:
    out: dict[str, list] = {}
    rows = con.execute(
        "SELECT station, last_updated, bikes, bikes_disabled, flags FROM snapshots WHERE last_updated BETWEEN ? AND ? ORDER BY station, last_updated",
        (start_epoch, end_epoch),
    )
    for st, lu, b, bd, fl in rows:
        out.setdefault(st, []).append((lu, b, bd, fl or ""))
    return out


def count(con: sqlite3.Connection) -> int:
    return con.execute("SELECT COUNT(*) FROM feed_updates").fetchone()[0]


def import_jsonl(con: sqlite3.Connection, jsonl: Path) -> int:
    """Load recordings made by evaluation/gbfs_logger.py (one JSON object per poll) into the store."""
    import json

    n = 0
    with jsonl.open(encoding="utf-8") as f, closing(con.cursor()):
        for line in f:
            row = json.loads(line)
            stations = {
                sid: LiveStation(
                    sid, capacity=s.get("capacity") or 0, bikes=s.get("bikes") or 0, ebikes=s.get("ebikes") or 0,
                    bikes_disabled=s.get("bikes_disabled") or 0, docks=s.get("docks") or 0, docks_disabled=s.get("docks_disabled") or 0,
                    installed=bool(s.get("installed", 1)), renting=bool(s.get("renting", 1)), returning=bool(s.get("returning", 1)),
                    last_reported=s.get("last_reported") or 0,
                )
                for sid, s in row["stations"].items()
            }
            n += write_snapshot(con, int(row["last_updated"]), int(row["last_updated"]), stations)
    return n
