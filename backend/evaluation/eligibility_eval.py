"""E7 source-eligibility rule: A = unfiltered relevance ranking, B = the same ranking + eligibility rule.

Follows the team's Hybrid AI studio design (same question, source texts and similarity method in A and B;
metadata is the only thing that changes between cases). The five studio cases are re-run against the
real registry in app/sources.py, followed by cases for the live GBFS feed and its per-station checks.
Similarity is a plain word-level TF-IDF cosine, written here with the standard library only.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import replace

from app.audit import LiveStation, audit_station
from app import live, sources
from app.sources import Source, eligible

PERIOD = "2026-09"
REGION = sources.REGION

DOCS = {
    "S1": "September 2026 Citi Bike trip data: trip records with start and end station, departures and arrivals by "
          "station, Jersey City and Hoboken, weekday and weekend mornings",
    "S2": "September 2026 Citi Bike operating report: ridership, operations and system performance summary",
    "S3": "Citi Bike user behavior insights presentation: historical rider behavior and station activity patterns",
}

BASE = {
    "S1": Source("S1", "Trip data CSV", "current", "verified", REGION, PERIOD, "2026-09-30", "Citi Bike System Data"),
    "S2": Source("S2", "Operating report", "current", "verified", REGION, PERIOD, "2026-09-30", "Citi Bike operator"),
    "S3": Source("S3", "User behavior presentation", "current", "unverified", "unknown", "unknown", "", "unverified uploader"),
}

STOP = {"the", "a", "of", "in", "and", "which", "what", "do", "did", "had", "have", "has", "for", "to", "more", "than"}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in STOP]


def _rank(question: str) -> list[tuple[str, float]]:
    docs = {k: Counter(_tokens(v)) for k, v in DOCS.items()}
    df = Counter(t for c in docs.values() for t in c)
    n = len(docs)
    idf = {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}

    def vec(c: Counter) -> dict[str, float]:
        v = {t: tf * idf.get(t, 0.0) for t, tf in c.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    q = vec(Counter(_tokens(question)))
    scores = {k: sum(w * vec(c).get(t, 0.0) for t, w in q.items()) for k, c in docs.items()}
    return sorted(scores.items(), key=lambda kv: -kv[1])


CASES = [
    ("1 Normal eligible case", "Which Jersey City stations have historically experienced more departures than arrivals during weekday mornings?", {}, "S1", "None expected"),
    ("2 Archived / stale", "What does the Sept 2026 operating report say about Citi Bike ridership?", {"S2": {"status": "archived"}}, None, "Stale status: no eligible result (appropriate abstention)"),
    ("3 Wrong scope", "Which JC stations need more bikes during weekend mornings?", {"S2": {"region": "NYC"}}, "S1", "Wrong scope"),
    ("4 Missing / uncertain authority", "What do historical Citi Bike user behavior insights suggest about station activity?", {}, "S1", "False authority avoided"),
    ("5 Valid source over-filtered", "Which stations had the most weekday morning departures in Sept 2026", {"S1": {"status": ""}}, "S2", "Over-filtering: the right source (S1) was rejected because its status field was blank"),
]


def run_studio_cases() -> list[dict]:
    out = []
    for name, question, edits, expect_b, risk in CASES:
        snap = {k: replace(v, **edits.get(k, {})) for k, v in BASE.items()}
        ranking = _rank(question)
        a_top = ranking[0][0]
        excluded, b_top = {}, None
        for sid, score in ranking:
            ok, reason = eligible(snap[sid], REGION, PERIOD)
            if ok and b_top is None:
                b_top = sid
            elif not ok:
                excluded[sid] = reason
        out.append({
            "case": name, "question": question, "metadata_changes": edits or "none",
            "A_baseline_top": a_top, "A_scores": {k: round(s, 3) for k, s in ranking},
            "B_eligible_top": b_top, "B_excluded": excluded,
            "expected_B_top": expect_b, "matches_expectation": b_top == expect_b, "risk": risk,
        })
    return out


def run_live_cases() -> list[dict]:
    """Source-level cases for the live feed (period 'live') and station-level cases for per-station checks."""
    cases = []
    for label, age in (("fresh feed (80 s old)", 80.0), ("stale feed (900 s old)", 900.0), ("feed with no timestamp", None)):
        used = sources.describe([sources.GBFS_INFO, sources.live_status_source(age), sources.TRIP_DATA], REGION, sources.LIVE_PERIOD)
        cases.append({"case": f"Live source: {label}", "used": [s["id"] for s in used["sources_used"]],
                      "excluded": {s["id"]: s["reason"] for s in used["sources_excluded"]}})
    now = 1_800_000_000
    base = {"installed": True, "renting": True, "returning": True, "last_reported": now - 60}
    for label, raw, cap in (
        ("healthy station", base, 30),
        ("station not renting", {**base, "renting": False}, 30),
        ("not installed", {**base, "installed": False}, 30),
        ("no last_reported", {**base, "last_reported": 0}, 30),
        ("last report 40 min ago", {**base, "last_reported": now - 2400}, 30),
        ("capacity missing", base, 0),
    ):
        st = LiveStation(id="X", capacity=cap, bikes=10, docks=cap - 10 if cap else 0, **raw)
        blocks = [c for c in audit_station(st, now, in_history=True) if c.severity == "block"]
        reason = "; ".join(c.message for c in blocks)
        cases.append({"case": f"Live station: {label}", "usable": not blocks, "reason": reason or "eligible"})
    return cases


def run() -> dict:
    studio = run_studio_cases()
    return {
        "studio_cases": studio,
        "summary": {
            "cases": len(studio),
            "B_matches_expectation": sum(c["matches_expectation"] for c in studio),
            "A_baseline_would_pick_ineligible": sum(
                eligible(replace(BASE[c["A_baseline_top"]], **(c["metadata_changes"] if isinstance(c["metadata_changes"], dict) else {}).get(c["A_baseline_top"], {})), REGION, PERIOD)[0] is False
                for c in studio
            ),
            "false_exclusions": [c["case"] for c in studio if c["case"].startswith("5")],
        },
        "live_cases": run_live_cases(),
    }
