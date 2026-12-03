"""Engine settings (config/engine.yaml) and the holiday list (config/holidays.json)."""

from __future__ import annotations

import json
from datetime import date
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import yaml

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


def _ns(obj: Any) -> Any:
    if isinstance(obj, dict):
        return SimpleNamespace(**{k: _ns(v) for k, v in obj.items()})
    return obj


@lru_cache(maxsize=1)
def raw() -> dict:
    return yaml.safe_load((CONFIG_DIR / "engine.yaml").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def cfg() -> SimpleNamespace:
    """Settings as attributes: cfg().pace.clip_max"""
    return _ns(raw())


@lru_cache(maxsize=1)
def holidays() -> dict[date, str]:
    data = json.loads((CONFIG_DIR / "holidays.json").read_text(encoding="utf-8"))
    return {date.fromisoformat(h["date"]): h["name"] for h in data["holidays"]}


@lru_cache(maxsize=1)
def flag_only_days() -> dict[date, str]:
    data = json.loads((CONFIG_DIR / "holidays.json").read_text(encoding="utf-8"))
    return {date.fromisoformat(h["date"]): h["name"] for h in data.get("flag_only", [])}


def day_type(d: date) -> str:
    """'offday' = weekend or listed holiday; otherwise 'weekday'."""
    return "offday" if d.weekday() >= 5 or d in holidays() else "weekday"
