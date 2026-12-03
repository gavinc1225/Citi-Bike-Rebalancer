"""Whole-day projection: simulate every station from `as_of` to midnight.

Each 15-minute step (split into sub-steps so arrivals and departures interleave): departures ~ Poisson(pace x
departure rate) and arrivals ~ Poisson(pace x arrival rate). A departure with no bike is a *missed pickup*;
an arrival with no free dock is a *missed return* (the rider rides on). Bikes stay in [0, usable_slots].

All stations and a range of "what if we had added/removed k bikes now" start levels run in one numpy pass with
common random numbers, so the results for different k are directly comparable (no simulation noise between
them). Seed 0, 200 runs by default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

import numpy as np

from app.clock import to_ny
from app.config import cfg

OFFSETS = np.arange(-20, 21)  # start levels evaluated: now + k bikes, k = -20..+20
K0 = 20  # index of offset 0 in OFFSETS


@dataclass
class StationInput:
    sid: str
    bikes: int
    usable: int  # bikes + free docks right now: the ceiling
    dep_rate: np.ndarray  # expected departures per 15-minute bin (96)
    arr_rate: np.ndarray


@dataclass
class StationProjection:
    sid: str
    bikes_now: int
    usable: int
    times: list[datetime]  # step boundaries, first = as_of
    mean: np.ndarray  # expected bikes at each boundary (T+1)
    p10: np.ndarray
    p90: np.ndarray
    p_empty_by: np.ndarray  # P(station has hit 0 bikes by this boundary)
    p_full_by: np.ndarray
    prob_empty: float
    prob_full: float
    empty_time: datetime | None  # first boundary where P(empty by then) >= 50%
    full_time: datetime | None
    expected_departures: float  # requested (before missed pickups)
    expected_arrivals: float
    missed_pickups: float
    missed_returns: float
    expected_end: float
    # Tables over start levels: index k in OFFSETS -> expected missed pickups / returns for the rest of the day
    mp_table: np.ndarray = field(repr=False, default_factory=lambda: np.zeros(len(OFFSETS)))
    mr_table: np.ndarray = field(repr=False, default_factory=lambda: np.zeros(len(OFFSETS)))
    valid: np.ndarray = field(repr=False, default_factory=lambda: np.ones(len(OFFSETS), dtype=bool))


def segments(as_of: datetime) -> tuple[list[tuple[int, float]], list[datetime]]:
    """(bin index, fraction of that 15-minute bin) for each step from as_of to midnight, and the boundaries."""
    as_of = to_ny(as_of)
    midnight = as_of.replace(hour=0, minute=0, second=0, microsecond=0)
    t = as_of.hour * 60 + as_of.minute + as_of.second / 60
    segs: list[tuple[int, float]] = []
    times = [as_of]
    while t < 1440 - 1e-9:
        nxt = min((int(t // 15) + 1) * 15, 1440)
        segs.append((min(int(t // 15), 95), (nxt - t) / 15))
        times.append(midnight + timedelta(minutes=nxt))
        t = nxt
    return segs, times


def simulate(stations: list[StationInput], as_of: datetime, pace: float) -> dict[str, StationProjection]:
    c = cfg().simulation
    segs, times = segments(as_of)
    N, S, K = len(stations), c.runs, len(OFFSETS)
    if N == 0:
        return {}
    rng = np.random.default_rng(c.seed)
    usable = np.array([s.usable for s in stations], dtype=float)
    now = np.array([s.bikes for s in stations], dtype=float)
    start = np.clip(now[:, None] + OFFSETS[None, :], 0, usable[:, None])  # (N, K)
    valid = (now[:, None] + OFFSETS[None, :] >= 0) & (now[:, None] + OFFSETS[None, :] <= usable[:, None])
    bikes = np.repeat(start[:, :, None], S, axis=2).astype(np.float32)  # (N, K, S)
    u3 = usable[:, None, None].astype(np.float32)
    mp = np.zeros((N, K, S), dtype=np.float32)
    mr = np.zeros((N, K, S), dtype=np.float32)
    dep_total = np.zeros((N, S))
    arr_total = np.zeros((N, S))
    dep_rates = np.stack([s.dep_rate for s in stations])  # (N, 96)
    arr_rates = np.stack([s.arr_rate for s in stations])
    T = len(segs)
    traj = np.zeros((T + 1, N, S), dtype=np.float32)
    traj[0] = now[:, None]
    hit_empty = np.zeros((N, S), dtype=bool)
    hit_full = np.zeros((N, S), dtype=bool)
    p_empty = np.zeros((T + 1, N))
    p_full = np.zeros((T + 1, N))
    hit_empty |= traj[0] <= 0
    hit_full |= traj[0] >= usable[:, None]
    p_empty[0], p_full[0] = hit_empty.mean(axis=1), hit_full.mean(axis=1)

    for t, (b, frac) in enumerate(segs):
        lam_d = pace * dep_rates[:, b] * frac / c.substeps
        lam_a = pace * arr_rates[:, b] * frac / c.substeps
        for _ in range(c.substeps):
            d = rng.poisson(np.repeat(lam_d[:, None], S, axis=1)).astype(np.float32)  # (N, S), shared across start levels
            a = rng.poisson(np.repeat(lam_a[:, None], S, axis=1)).astype(np.float32)
            dep_total += d
            arr_total += a
            served = np.minimum(d[:, None, :], bikes)
            mp += d[:, None, :] - served
            bikes -= served
            recv = np.minimum(a[:, None, :], u3 - bikes)
            mr += a[:, None, :] - recv
            bikes += recv
            cur = bikes[:, K0, :]
            hit_empty |= cur <= 0
            hit_full |= cur >= usable[:, None]
        traj[t + 1] = bikes[:, K0, :]
        p_empty[t + 1], p_full[t + 1] = hit_empty.mean(axis=1), hit_full.mean(axis=1)

    out: dict[str, StationProjection] = {}
    for i, s in enumerate(stations):
        tr = traj[:, i, :]  # (T+1, S)
        e_idx = np.argmax(p_empty[:, i] >= 0.5) if (p_empty[:, i] >= 0.5).any() else None
        f_idx = np.argmax(p_full[:, i] >= 0.5) if (p_full[:, i] >= 0.5).any() else None
        out[s.sid] = StationProjection(
            sid=s.sid, bikes_now=s.bikes, usable=s.usable, times=times,
            mean=tr.mean(axis=1), p10=np.percentile(tr, 10, axis=1), p90=np.percentile(tr, 90, axis=1),
            p_empty_by=p_empty[:, i], p_full_by=p_full[:, i],
            prob_empty=float(hit_empty[i].mean()), prob_full=float(hit_full[i].mean()),
            empty_time=times[int(e_idx)] if e_idx is not None else None,
            full_time=times[int(f_idx)] if f_idx is not None else None,
            expected_departures=float(dep_total[i].mean()), expected_arrivals=float(arr_total[i].mean()),
            missed_pickups=float(mp[i, K0].mean()), missed_returns=float(mr[i, K0].mean()),
            expected_end=float(tr[-1].mean()),
            mp_table=mp[i].mean(axis=1), mr_table=mr[i].mean(axis=1), valid=valid[i],
        )
    return out
