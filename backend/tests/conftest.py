from __future__ import annotations

import json

import pandas as pd
import pytest

from app.constants import ARTIFACTS


def _require(name: str):
    path = ARTIFACTS / name
    if not path.exists():
        pytest.fail(f"{path} missing; run `make data` first")
    return path


@pytest.fixture(scope="session")
def stations() -> list[dict]:
    return json.loads(_require("stations.json").read_text())


@pytest.fixture(scope="session")
def panel() -> pd.DataFrame:
    df = pd.read_parquet(_require("panel.parquet"))
    df["date"] = df["ts"].dt.date
    return df


@pytest.fixture(scope="session")
def hist_mean() -> pd.DataFrame:
    return pd.read_parquet(_require("hist_mean.parquet"))


@pytest.fixture(scope="session")
def gbm() -> pd.DataFrame:
    return pd.read_parquet(_require("gbm_forecast.parquet"))


# ---- engine fixtures (shared across test files; the September build takes about 35 s, so it runs once)
@pytest.fixture(scope="session")
def sept_trips():
    from app.constants import DATA_CSV
    from pipeline import trips_source

    return trips_source.extract_trips(DATA_CSV)


@pytest.fixture(scope="session")
def sept_raw(sept_trips):
    from pipeline.history_build import build_history

    return build_history(sept_trips, "JC-202609-citibike-tripdata.csv")


@pytest.fixture(scope="session")
def sept_history(sept_raw):
    from app import history

    return history.from_raw(sept_raw)


@pytest.fixture(scope="session")
def oct_history():
    from app import history

    return history.load()
