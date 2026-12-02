"""Shared data, baselines and scoring for GCN.ipynb, RAG.ipynb and LLM.ipynb.

Every notebook answers the same question: how many e-bikes need to be at each station at the start of
an hour so riders don't find it empty? This module makes sure they are compared on equal terms:

Usage from a notebook (run from the notebooks/ folder):

    import benchmark as bm
    B = bm.Benchmark()
    B.add("my model", mean={"calib": ..., "test": ...}, upper={"calib": ..., "test": ...})
    B.results()
    B.save("my model"); B.leaderboard()     # compare against what the other notebooks saved
"""
import io
import re
import zipfile
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests

MONTH = "202609"       
N_STATIONS = 250     
SERVICE_LEVEL = 0.95     
WARMUP_DAYS, TRAIN_DAYS, CALIB_DAYS = 7, 12, 5  

DATA_DIR = Path(__file__).resolve().parent / "data"
RESULTS_DIR = DATA_DIR / "results"
GBFS = "https://gbfs.lyft.com/gbfs/2.3/bkn/en"
BASELINES = ["historical mean", "same hour last week"]
# Methods shown on the leaderboard besides the baselines. Other saved results stay on disk but are hidden.
LEADERBOARD_METHODS = ["GCN", "RAG", "LLM"]
# Columns shown on the leaderboard.
LEADERBOARD_COLUMNS = ["riders stranded"]


# ---------------------------------------------------------------- data loading

def _iter_csvs(zf):
    # Monthly files are a zip of CSVs (sometimes nested zips)
    for name in zf.namelist():
        if name.startswith("__MACOSX"):
            continue
        if name.endswith(".csv"):
            yield name, zf.open(name)
        elif name.endswith(".zip"):
            yield from _iter_csvs(zipfile.ZipFile(io.BytesIO(zf.read(name))))


def load_trips(month=MONTH):
    """Hourly e-bike departures/arrivals per station, and daily station-to-station trip counts."""
    zip_path = DATA_DIR / f"{month}-citibike-tripdata.zip"
    hourly_path = DATA_DIR / f"{month}-ebike-station-hourly.csv.gz"
    od_path = DATA_DIR / f"{month}-ebike-od-daily.csv.gz"
    if not (hourly_path.exists() and od_path.exists()):
        if not zip_path.exists():
            DATA_DIR.mkdir(exist_ok=True)
            url = f"https://s3.amazonaws.com/tripdata/{month}-citibike-tripdata.zip"
            print("downloading", url)
            with requests.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(zip_path, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
        cols = ["rideable_type", "started_at", "ended_at", "start_station_id", "end_station_id",
                "start_station_name", "start_lat", "start_lng"]
        deps, arrs, names, ods = [], [], [], []
        with zipfile.ZipFile(zip_path) as zf:
            for name, fh in _iter_csvs(zf):
                df = pd.read_csv(fh, usecols=cols, dtype={"start_station_id": str, "end_station_id": str})
                df = df[df.rideable_type == "electric_bike"]
                print(f"{name}: {len(df):,} e-bike trips")
                s = pd.to_datetime(df.started_at, format="mixed").dt.floor("h")
                e = pd.to_datetime(df.ended_at, format="mixed").dt.floor("h")
                deps.append(pd.DataFrame({"station_id": df.start_station_id, "hour": s}).dropna()
                            .value_counts().rename("departures"))
                arrs.append(pd.DataFrame({"station_id": df.end_station_id, "hour": e}).dropna()
                            .value_counts().rename("arrivals"))
                names.append(df[["start_station_id", "start_station_name", "start_lat", "start_lng"]].dropna()
                             .drop_duplicates("start_station_id"))
                ods.append(pd.DataFrame({"src": df.start_station_id, "dst": df.end_station_id,
                                         "date": s.dt.normalize()}).dropna().value_counts().rename("trips"))
        if not hourly_path.exists():
            dep = pd.concat(deps).groupby(level=[0, 1]).sum()
            arr = pd.concat(arrs).groupby(level=[0, 1]).sum()
            h = pd.concat([dep, arr], axis=1).fillna(0).astype(int).reset_index()
            st = (pd.concat(names).drop_duplicates("start_station_id")
                  .rename(columns={"start_station_id": "station_id", "start_station_name": "name",
                                   "start_lat": "lat", "start_lng": "lng"}))
            h.merge(st, on="station_id", how="left").to_csv(hourly_path, index=False)
        pd.concat(ods).groupby(level=[0, 1, 2]).sum().reset_index().to_csv(od_path, index=False)

    hourly_raw = pd.read_csv(hourly_path, dtype={"station_id": str}, parse_dates=["hour"])
    od = pd.read_csv(od_path, dtype={"src": str, "dst": str}, parse_dates=["date"])
    return hourly_raw, od


def load_weather(hours):
    """Hourly Open-Meteo archive weather for Midtown (cached to disk); NaN if unavailable."""
    path = DATA_DIR / f"{hours[0]:%Y%m}-weather.csv"
    cols = ["temp_c", "precip_mm", "wind_kmh"]
    if path.exists():
        return pd.read_csv(path, index_col=0, parse_dates=True).reindex(hours)[cols]
    try:
        w = requests.get("https://archive-api.open-meteo.com/v1/archive", timeout=30, params={
            "latitude": 40.75, "longitude": -73.98,
            "start_date": hours[0].date().isoformat(), "end_date": hours[-1].date().isoformat(),
            "hourly": "temperature_2m,precipitation,wind_speed_10m", "timezone": "America/New_York"}).json()["hourly"]
        weather = (pd.DataFrame(w).set_index(pd.to_datetime(w["time"])).reindex(hours)
                   .rename(columns={"temperature_2m": "temp_c", "precipitation": "precip_mm",
                                    "wind_speed_10m": "wind_kmh"})[cols])
        weather.to_csv(path)
        return weather
    except Exception as exc:
        print("weather unavailable, continuing without it:", exc)
        return pd.DataFrame(np.nan, index=hours, columns=cols)


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


# ---------------------------------------------------------------- the benchmark

class Benchmark:
    """Shared data, split, baselines, calibration and scoring. See the module docstring."""

    def __init__(self, month=MONTH, n_stations=N_STATIONS, service_level=SERVICE_LEVEL, verbose=True):
        self.month, self.service_level = month, service_level
        self.month_start = pd.Timestamp(f"{month[:4]}-{month[4:]}-01")
        self.month_end = self.month_start + pd.offsets.MonthBegin(1)

        hourly_raw, self.od = load_trips(month)
        self.hourly_raw = hourly_raw[(hourly_raw.hour >= self.month_start) & (hourly_raw.hour < self.month_end)]

        # Busiest stations, as dense [hour, station] arrays (missing hours = 0 trips)
        self.top = self.hourly_raw.groupby("station_id").departures.sum().nlargest(n_stations).index
        self.stations = (self.hourly_raw[self.hourly_raw.station_id.isin(self.top)].drop_duplicates("station_id")
                         .set_index("station_id").loc[self.top, ["name", "lat", "lng"]])
        self.hours = pd.date_range(self.month_start, self.month_end, freq="h", inclusive="left")
        panel = self.hourly_raw[self.hourly_raw.station_id.isin(self.top)]
        grid = lambda col: (panel.pivot_table(index="hour", columns="station_id", values=col, aggfunc="sum")
                            .reindex(index=self.hours, columns=self.top).fillna(0).to_numpy(np.float32))
        self.DEP, self.ARR = grid("departures"), grid("arrivals")
        self.T, self.N = self.DEP.shape

        # Calendar split
        t0 = self.month_start + pd.Timedelta(days=WARMUP_DAYS)
        t1, t2 = t0 + pd.Timedelta(days=TRAIN_DAYS), t0 + pd.Timedelta(days=TRAIN_DAYS + CALIB_DAYS)
        self.split = np.select([self.hours < t0, self.hours < t1, self.hours < t2],
                               ["warmup", "train", "calib"], "test")
        self.idx = {s: np.where(self.split == s)[0] for s in ["train", "calib", "test"]}
        self.hod, self.dow = self.hours.hour.to_numpy(), self.hours.dayofweek.to_numpy()
        self.weekend = (self.dow >= 5).astype(np.float32)
        self.weather = load_weather(self.hours)

        # Historical mean per station x hour-of-day x weekday/weekend, from training days only
        tr = self.idx["train"]
        HIST = np.zeros((2, 24, self.N), np.float32)
        for we in (0, 1):
            for h in range(24):
                m = tr[(self.hod[tr] == h) & (self.weekend[tr] == we)]
                HIST[we, h] = self.DEP[m].mean(0) if len(m) else self.DEP[tr[self.hod[tr] == h]].mean(0)
        self.hist_t = HIST[self.weekend.astype(int), self.hod]        # [T, N]
        self.last_week = np.roll(self.DEP, 168, axis=0)                 # [T, N], valid after the warm-up

        self.y = {s: self.DEP[self.idx[s]] for s in ["calib", "test"]}
        self.busy = self.hist_t[self.idx["test"]] >= 2                  # model-independent "busy" definition

        self.methods = {}       # name -> [ {seed, mean, upper, offset, stock} ]
        self.fixed = {}         # name -> (stock_test, mean_test): scored as-is, no calibration
        for name, f in zip(BASELINES, [self.hist_t, self.last_week]):
            sl = {s: f[self.idx[s]] for s in ["calib", "test"]}
            self.add(name, mean=sl, upper=sl)

        if verbose:
            print(f"{self.hourly_raw.departures.sum():,} e-bike departures in {month}; "
                  f"{self.T} hours x {self.N} stations, mean {self.DEP.mean():.2f} departures per station-hour")
            for s, ix in self.idx.items():
                print(f"{s:>5}: {self.hours[ix[0]]:%a %d %b} - {self.hours[ix[-1]]:%a %d %b}  ({len(ix)} hours)")

    # ------------------------------------------------------------ helpers for method notebooks

    def to_grid(self, frame, col, split):
        """Long frame (station_id, hour, col) -> [hours in split, station] array in benchmark order."""
        return (frame.pivot_table(index="hour", columns="station_id", values=col, aggfunc="first")
                .reindex(index=self.hours[self.idx[split]], columns=self.top).to_numpy(np.float64))

    def calibrate_offset(self, upper_cal, target=None):
        """Smallest additive offset (0.05 steps) whose stock reaches `target` coverage on calibration days."""
        target = self.service_level if target is None else target
        y = self.y["calib"]
        cov = lambda off: (np.ceil(np.clip(upper_cal + off, 0, None)) >= y).mean()
        lo, hi = -5.0, 5.0
        while cov(hi) < target and hi < 1000:
            hi *= 2
        if cov(lo) >= target:
            return lo
        while hi - lo > 0.05:           # coverage is monotone in the offset
            mid = (lo + hi) / 2
            lo, hi = (lo, mid) if cov(mid) >= target else (mid, hi)
        return round(hi, 2)

    @staticmethod
    def stock_for(upper, offset):
        return np.ceil(np.clip(upper + offset, 0, None))

    def score(self, stock, mean_pred=None):
        y = self.y["test"]
        return {"test MAE (mean)": np.abs(mean_pred - y).mean() if mean_pred is not None else np.nan,
                "service level (all hours)": (stock >= y).mean(),
                "service level (busy hours)": (stock[self.busy] >= y[self.busy]).mean(),
                "riders stranded": np.clip(y - stock, 0, None).sum(),
                "avg bikes held": stock.mean(),
                "idle bikes / hour": np.clip(stock - y, 0, None).mean()}

    # ------------------------------------------------------------ submitting methods

    def add(self, name, mean, upper, seed=0):
        """Register a method. `mean` and `upper` are dicts {"calib": [Hc, N], "test": [Ht, N]}.

        The offset is calibrated on the calibration days, so `upper` only needs the right shape
        (higher where demand is more uncertain); it does not need to hit the service level itself.
        """
        for s in ["calib", "test"]:
            for what, a in [("mean", mean), ("upper", upper)]:
                if np.shape(a[s]) != self.y[s].shape:
                    raise ValueError(f"{name}: {what}[{s!r}] has shape {np.shape(a[s])}, expected {self.y[s].shape}")
                if np.isnan(a[s]).any():
                    raise ValueError(f"{name}: {what}[{s!r}] contains NaN")
        off = self.calibrate_offset(upper["calib"])
        runs = [r for r in self.methods.get(name, []) if r["seed"] != seed]
        runs.append({"seed": seed, "mean": mean, "upper": upper, "offset": off,
                     "stock": self.stock_for(upper["test"], off)})
        self.methods[name] = runs
        return off

    def add_fixed(self, name, stock_test, mean_test=None):
        """Score a stock rule as-is, with no calibration (for example a model's raw quantile)."""
        self.fixed[name] = (np.asarray(stock_test, float), mean_test)

    def stock(self, name, seed=None):
        if name in self.fixed:
            return self.fixed[name][0]
        runs = self.methods[name]
        return next((r for r in runs if r["seed"] == seed), runs[0])["stock"]

    def offset(self, name, seed=None):
        runs = self.methods[name]
        return next((r for r in runs if r["seed"] == seed), runs[0])["offset"]

    # ------------------------------------------------------------ comparison

    def _rows(self, methods, fixed, unbuffered):
        rows = []
        for name, runs in methods.items():
            for r in runs:
                rows.append({"strategy": name, "seed": r["seed"], "offset": r["offset"],
                             **self.score(r["stock"], r["mean"]["test"])})
            if unbuffered and name not in BASELINES:
                r = runs[0]
                rows.append({"strategy": f"{name} mean, no buffer", "seed": r["seed"],
                             **self.score(np.ceil(r["mean"]["test"]), r["mean"]["test"])})
        for name, (stock, mean_pred) in fixed.items():
            rows.append({"strategy": name, **self.score(stock, mean_pred)})
        return pd.DataFrame(rows)

    def _table(self, per_run, show=True, columns=None):
        metrics = per_run.drop(columns=["seed", "offset"], errors="ignore")
        agg = metrics.groupby("strategy", sort=False).agg(["mean", "std"])
        summary = agg.xs("mean", axis=1, level=1)
        summary.insert(0, "offset", per_run.groupby("strategy", sort=False).offset.mean())
        spread = agg.xs("std", axis=1, level=1).dropna(how="all")
        if columns is not None:
            summary = summary[columns]
            spread = spread[[c for c in columns if c in spread.columns]]
        if show:
            print(summary.round(3).to_string())
            if len(spread):
                print("\nstd across seeds:\n" + spread.round(3).to_string())
        return summary

    def results(self, unbuffered=True, show=True):
        """Test-day table for the baselines and every method added in this notebook (mean over seeds)."""
        return self._table(self._rows(self.methods, self.fixed, unbuffered), show)

    def save(self, name):
        """Save a method's calibration and test forecasts so the other notebooks can compare against it."""
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        runs = self.methods[name]
        np.savez_compressed(
            RESULTS_DIR / f"{_slug(name)}.npz", name=name, month=self.month, n=self.N,
            service_level=self.service_level, stations=np.asarray(self.top, dtype=str), seeds=[r["seed"] for r in runs],
            **{f"{w}_{s}": np.stack([r[w][s] for r in runs]) for w in ["mean", "upper"] for s in ["calib", "test"]})

    def leaderboard(self, unbuffered=False, show=True):
        """Baselines plus every method saved by any notebook (GCN, RAG, LLM, ...) on the same test days."""
        methods = {b: self.methods[b] for b in BASELINES}
        for path in sorted(RESULTS_DIR.glob("*.npz")):
            z = np.load(path, allow_pickle=False)
            if (str(z["month"]) != self.month or int(z["n"]) != self.N or float(z["service_level"]) != self.service_level
                    or list(z["stations"]) != list(self.top)):
                print(f"skipping {path.name}: saved with a different month, station set or service level")
                continue
            name, runs = str(z["name"]), []
            if name not in LEADERBOARD_METHODS:
                continue
            for i, seed in enumerate(z["seeds"]):
                mean = {s: z[f"mean_{s}"][i] for s in ["calib", "test"]}
                upper = {s: z[f"upper_{s}"][i] for s in ["calib", "test"]}
                off = self.calibrate_offset(upper["calib"])
                runs.append({"seed": int(seed), "mean": mean, "upper": upper, "offset": off,
                             "stock": self.stock_for(upper["test"], off)})
            methods[name] = runs
        return self._table(self._rows(methods, {}, unbuffered), show, columns=LEADERBOARD_COLUMNS)

    # ------------------------------------------------------------ plots

    def _names(self, names):
        return names if names is not None else list(self.methods)

    def plot_frontier(self, names=None, levels=np.linspace(0.80, 0.99, 12)):
        """Test service level vs average bikes held, recalibrating the offset for each target level."""
        fig, ax = plt.subplots(figsize=(8, 4))
        for i, name in enumerate(self._names(names)):
            r = self.methods[name][0]
            pts = []
            for lv in levels:
                s = self.stock_for(r["upper"]["test"], self.calibrate_offset(r["upper"]["calib"], lv))
                pts.append(((s >= self.y["test"]).mean(), s.mean()))
            pts = np.array(pts)
            style = dict(c="C7", ls=":" if i else "-") if name in BASELINES else {}
            ax.plot(pts[:, 1], pts[:, 0], "o-", label=name, **style)
        ax.set_xlabel("average e-bikes held per station-hour"); ax.set_ylabel("test service level")
        ax.set_title("Bikes needed to hit each service level (up-left is better)"); ax.legend(); ax.grid(alpha=0.3)
        plt.show()

    def plot_by_hour(self, names=None):
        names = self._names(names) + [n for n in self.fixed if names is None]
        cov = pd.DataFrame({n: (self.stock(n) >= self.y["test"]).mean(1) for n in names},
                           index=self.hours[self.idx["test"]]).groupby(lambda h: h.hour).mean()
        ax = cov.plot(figsize=(10, 3.5), marker="o", title="Test service level by hour of day")
        ax.axhline(self.service_level, ls="--", c="grey"); ax.set_xlabel("hour"); ax.set_ylim(0.4, 1.01)
        plt.show()

    def plot_station_day(self, names, dayofweek=1):
        """Busiest station on one test day: stock targets vs actual departures."""
        y = self.y["test"]
        s_i = int(np.argmax(y.sum(0)))
        mask = self.hours[self.idx["test"]].dayofweek == dayofweek
        hh = self.hours[self.idx["test"]][mask].hour
        fig, ax = plt.subplots(figsize=(10, 3.5))
        ax.bar(hh, y[mask, s_i], color="lightgrey", label="actual e-bike departures")
        for i, n in enumerate(names):
            ax.step(hh, self.stock(n)[mask, s_i], where="mid", lw=2 if i == 0 else 1.5,
                    ls="-" if i == 0 else "--", label=f"{n} stock target")
        ax.set_title(self.stations.name.iloc[s_i]); ax.set_xlabel("hour"); ax.legend()
        plt.show()

    # ------------------------------------------------------------ live check

    @staticmethod
    def next_hour():
        return pd.Timestamp.now(tz="America/New_York").tz_localize(None).floor("h") + pd.Timedelta(hours=1)

    def proxy_t(self, target_hour):
        """Trip files lag by weeks, so the latest test hour with the same weekday and hour stands in."""
        return max(t for t in self.idx["test"]
                   if self.hod[t] == target_hour.hour and self.dow[t] == target_hour.dayofweek)

    def live_plan(self, forecast, target_stock):
        """Compare per-station targets (length-N arrays, benchmark order) with the live GBFS feed."""
        info = pd.DataFrame(requests.get(f"{GBFS}/station_information.json", timeout=30).json()["data"]["stations"])
        status = pd.DataFrame(requests.get(f"{GBFS}/station_status.json", timeout=30).json()["data"]["stations"])
        live = (info[["station_id", "short_name", "capacity"]]
                .merge(status[["station_id", "num_ebikes_available", "num_docks_available"]], on="station_id")
                .rename(columns={"station_id": "gbfs_id", "short_name": "station_id"})
                .drop_duplicates("station_id").set_index("station_id"))
        plan = (self.stations.assign(forecast=np.asarray(forecast, float),
                                     target_stock=np.asarray(target_stock).astype(int))
                .join(live, how="inner"))
        plan["deficit"] = (plan.target_stock - plan.num_ebikes_available).clip(lower=0)
        plan["deliverable_now"] = np.minimum(plan.deficit, plan.num_docks_available)
        plan["over_capacity"] = plan.target_stock > plan.capacity
        return plan.sort_values("deficit", ascending=False)

    @staticmethod
    def describe_plan(plan, target_hour, proxy_hour):
        print(f"Target hour {target_hour:%a %H:00} (inputs from {proxy_hour:%a %d %b %H:00}): "
              f"{(plan.deficit > 0).sum()} of {len(plan)} stations short, {plan.deficit.sum()} e-bikes needed, "
              f"{plan.over_capacity.sum()} need a mid-hour refill")
        return plan[["name", "forecast", "target_stock", "num_ebikes_available", "capacity", "deficit",
                     "deliverable_now", "over_capacity"]].head(15).round(1)
