"""Synthetic live snapshots built from a trip file, so pace and evaluation can be tested without the network.

For one day, every station's bike count at each interval is `offset + cumulative(arrivals - departures)`, which
is exactly the statistic a collector sees when it polls the feed every `interval` seconds.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from app.clock import tz
from app.pace import Series


def series_from_trips(trips: pd.DataFrame, day: date, station_ids: list[str], interval: int = 60,
                      start_hour: int = 5, end_minute: int = 1440, offset: int = 30) -> Series:
    """Snapshot series (last_updated, bikes, bikes_disabled, flags) per station for one day, from 5 am to `end_minute`."""
    zone = tz()
    midnight = datetime(day.year, day.month, day.day, tzinfo=zone)
    n = end_minute * 60 // interval
    index = {s: i for i, s in enumerate(station_ids)}
    net = np.zeros((len(station_ids), n + 1))
    d0, d1 = pd.Timestamp(day), pd.Timestamp(day + timedelta(days=1))
    for col, id_col, sign in (("started_at", "start_station_id", -1), ("ended_at", "end_station_id", 1)):
        t = trips[(trips[col] >= d0) & (trips[col] < d1)]
        t = t[t[id_col].isin(index)]
        sec = (t[col].dt.hour * 3600 + t[col].dt.minute * 60 + t[col].dt.second).to_numpy()
        b = np.minimum(sec // interval, n)
        np.add.at(net, (t[id_col].map(index).to_numpy(), b), sign)
    bikes = offset + net.cumsum(axis=1)
    first = start_hour * 3600 // interval
    out: Series = {}
    for sid, i in index.items():
        out[sid] = [
            (int((midnight + timedelta(seconds=k * interval)).timestamp()), int(bikes[i, k]), 0, "")
            for k in range(first, n + 1)
        ]
    return out
