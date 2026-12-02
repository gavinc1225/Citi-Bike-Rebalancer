"""Runs the A3 evaluation and writes machine-readable results to docs/a3/results/.

    cd backend && uv run python -m evaluation.run_eval

Every number quoted in the A3 report comes from these files. E4 improves as the GBFS logger
(evaluation/gbfs_logger.py) records more hours; rerun this script to refresh it.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone

from app.constants import REPO_ROOT
from evaluation import eligibility_eval, forecast_eval, geocode_eval, live_eval, planner_eval

RESULTS = REPO_ROOT / "docs" / "a3" / "results"
BACKEND = REPO_ROOT / "backend"


def _git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        return "unknown"


def e6_boundaries() -> dict:
    """Run the boundary and live-mode tests and record the outcome."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "tests/test_boundaries.py", "tests/test_live.py", "-p", "no:cacheprovider"],
        cwd=BACKEND, capture_output=True, text=True,
    )
    tail = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else ""
    m = re.search(r"(\d+) passed", tail)
    f = re.search(r"(\d+) failed", tail)
    return {"command": "pytest tests/test_boundaries.py tests/test_live.py", "result_line": tail,
            "passed": int(m.group(1)) if m else 0, "failed": int(f.group(1)) if f else 0}


JOBS = [
    ("e1_forecast", forecast_eval.e1_forecast_accuracy),
    ("e2_capacity", forecast_eval.e2_capacity_blind),
    ("e2b_live_vs_flow_only", forecast_eval.live_vs_flow_only),
    ("e3_planner", planner_eval.run),
    ("e4_live", live_eval.run),
    ("e5_geocode", geocode_eval.run),
    ("e6_boundaries", e6_boundaries),
    ("e7_eligibility", eligibility_eval.run),
]


def main() -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    meta = {"generated_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "git_sha": _git_sha()}
    for name, fn in JOBS:
        print(f"running {name} ...", flush=True)
        result = fn()
        (RESULTS / f"{name}.json").write_text(json.dumps({"_meta": meta, **result}, indent=1, default=str), encoding="utf-8")
    print(f"results written to {RESULTS}")


if __name__ == "__main__":
    main()
