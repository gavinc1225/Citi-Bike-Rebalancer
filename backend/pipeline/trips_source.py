"""Find, download and load the newest Jersey City trip file.

S3 file names are inconsistent (`JC-202609-citibike-tripdata.csv.zip` and `JC-202610-citibike-tripdata.zip`
both exist), zips may be nested, and a month can appear twice (one full file plus chunks), so we match
both styles, extract recursively, and de-duplicate on ride_id.
"""

from __future__ import annotations

import io
import re
import urllib.request
import zipfile
from pathlib import Path

import pandas as pd

LISTING_URL = "https://tripdata.s3.amazonaws.com/?prefix=JC-"
FILE_URL = "https://tripdata.s3.amazonaws.com/{key}"
NAME_RE = re.compile(r"^JC-(\d{6})-citibike-tripdata(\.csv)?\.zip$")
EXPECTED_COLUMNS = [
    "ride_id", "rideable_type", "started_at", "ended_at", "start_station_name", "start_station_id",
    "end_station_name", "end_station_id", "start_lat", "start_lng", "end_lat", "end_lng", "member_casual",
]


class SchemaError(ValueError):
    """The trip file does not have the 13 expected columns."""


def parse_listing(xml: str) -> list[str]:
    """File names from the S3 XML listing (the index.html page is JavaScript-rendered, so we use the XML)."""
    return re.findall(r"<Key>([^<]+)</Key>", xml)


def newest_key(keys: list[str]) -> tuple[str, str]:
    """(YYYYMM, key) of the newest matching file; the largest month wins, either naming style."""
    found = [(m.group(1), k) for k in keys if (m := NAME_RE.match(k.rsplit("/", 1)[-1]))]
    if not found:
        raise LookupError("no JC trip files in the listing")
    return max(found)


def fetch_text(url: str, timeout: int = 30) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return r.read().decode("utf-8")


def download(key: str, dest_dir: Path, timeout: int = 180) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / key
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    with urllib.request.urlopen(FILE_URL.format(key=key), timeout=timeout) as r:
        dest.write_bytes(r.read())
    return dest


def local_candidates(data_dir: Path) -> list[tuple[str, Path]]:
    """Trip files already on disk (data/ and data/raw/), as (YYYYMM, path)."""
    out = []
    for folder in (data_dir, data_dir / "raw"):
        for p in folder.glob("JC-*"):
            m = re.match(r"^JC-(\d{6})-citibike-tripdata", p.name)
            if m and p.suffix in (".zip", ".csv"):
                out.append((m.group(1), p))
    return sorted(out, key=lambda t: (t[0], t[1].suffix == ".zip"))


def _read_csv(data: bytes) -> pd.DataFrame:
    header = pd.read_csv(io.BytesIO(data), nrows=0)
    if list(header.columns) != EXPECTED_COLUMNS:
        raise SchemaError(f"columns differ from the expected 13: {list(header.columns)}")
    return pd.read_csv(
        io.BytesIO(data), dtype={"start_station_id": str, "end_station_id": str},
        parse_dates=["started_at", "ended_at"], low_memory=False,
    )


def _walk_zip(buf: bytes, depth: int = 0) -> list[pd.DataFrame]:
    frames = []
    with zipfile.ZipFile(io.BytesIO(buf)) as z:
        for info in z.infolist():
            name = info.filename
            if name.startswith("__MACOSX") or info.is_dir():
                continue
            if name.lower().endswith(".zip") and depth < 4:
                frames += _walk_zip(z.read(info), depth + 1)
            elif name.lower().endswith(".csv"):
                frames.append(_read_csv(z.read(info)))
    return frames


def extract_trips(path: Path) -> pd.DataFrame:
    """All trips in a zip or csv (nested zips handled), validated and de-duplicated on ride_id."""
    raw = path.read_bytes()
    frames = [_read_csv(raw)] if path.suffix == ".csv" else _walk_zip(raw)
    if not frames:
        raise SchemaError(f"{path.name}: no csv inside")
    for f in frames:
        if list(f.columns) != EXPECTED_COLUMNS:
            raise SchemaError(f"{path.name}: columns differ from the expected 13: {list(f.columns)}")
    trips = pd.concat(frames, ignore_index=True)
    return trips.drop_duplicates("ride_id").reset_index(drop=True)


def load_newest(data_dir: Path, offline: bool = False) -> tuple[Path, pd.DataFrame, str]:
    """Newest trip file: from S3 if reachable (and newer than anything local), else the newest local file."""
    local = local_candidates(data_dir)
    path, note = None, "newest file already on disk"
    if not offline:
        try:
            ym, key = newest_key(parse_listing(fetch_text(LISTING_URL)))
            if not local or ym >= local[-1][0]:
                path, note = download(key, data_dir / "raw"), f"downloaded {key} from S3"
        except Exception as exc:  # network down, listing changed: fall back to what we have
            note = f"S3 unavailable ({type(exc).__name__}); using the newest file on disk"
    if path is None:
        if not local:
            raise FileNotFoundError("no trip file on disk and S3 is not reachable")
        path = local[-1][1]
    return path, extract_trips(path), note
