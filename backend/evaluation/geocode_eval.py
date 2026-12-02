"""E5 location search: accuracy on answerable queries and safety on out-of-area / nonsense queries.

The metric that matters for safety is the *false-confident rate*: queries that should be refused
(NONE) but still return a station the UI would present as a match. The acceptance threshold is chosen on
the dev half of the set (every other row within each category) and checked on the held-out half.
"""

from __future__ import annotations

import csv
from collections import defaultdict

from app.constants import REPO_ROOT
from app.grounding import default_grounder

CSV = REPO_ROOT / "docs" / "a3" / "eval" / "geocode_queries.csv"
THRESHOLDS = [round(0.1 * i, 2) for i in range(0, 10)] + [0.95]


def load_queries() -> list[dict]:
    with CSV.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["acceptable"] = set() if r["acceptable_ids"] == "NONE" else set(r["acceptable_ids"].split("|"))
    return rows


def _split(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """Dev = even-numbered rows within each category, test = odd-numbered (deterministic, stratified)."""
    seen: dict[str, int] = defaultdict(int)
    dev, test = [], []
    for r in rows:
        (dev if seen[r["category"]] % 2 == 0 else test).append(r)
        seen[r["category"]] += 1
    return dev, test


def _outcome(r: dict, threshold: float, guards: bool = True) -> dict:
    results = default_grounder().search(r["query"], k=3, guards=guards)
    top = results[0] if results else None
    confident = bool(top and (top["source"] == "alias" or top["score"] >= threshold))
    ids = [x["id"] for x in results]
    return {
        "query": r["query"], "category": r["category"], "top": top["name"] if top else None,
        "top_score": top["score"] if top else None, "top_source": top["source"] if top else None,
        "confident": confident,
        "top1_correct": bool(top and top["id"] in r["acceptable"]),
        "top3_correct": any(i in r["acceptable"] for i in ids),
        "answerable": bool(r["acceptable"]),
    }


def _score(rows: list[dict], threshold: float, guards: bool = True) -> dict:
    outs = [_outcome(r, threshold, guards) for r in rows]
    ans = [o for o in outs if o["answerable"]]
    non = [o for o in outs if not o["answerable"]]
    confident_wrong = sum(o["confident"] and not o["top1_correct"] for o in ans)
    return {
        "threshold": threshold,
        "answerable": len(ans),
        "top1_accuracy_unthresholded": round(sum(o["top1_correct"] for o in ans) / len(ans), 3),
        "top3_recall": round(sum(o["top3_correct"] for o in ans) / len(ans), 3),
        "answered_correctly": round(sum(o["confident"] and o["top1_correct"] for o in ans) / len(ans), 3),
        "abstained_on_answerable": round(sum(not o["confident"] for o in ans) / len(ans), 3),
        "confident_but_wrong_on_answerable": confident_wrong,
        "should_refuse": len(non),
        "false_confident_on_should_refuse": sum(o["confident"] for o in non),
        "false_confident_rate": round(sum(o["confident"] for o in non) / len(non), 3) if non else None,
    }


def run() -> dict:
    rows = load_queries()
    dev, test = _split(rows)

    def cost(s: dict) -> float:  # a wrong confident answer costs 3x an abstention (the user can still tap the map)
        wrong = s["confident_but_wrong_on_answerable"] + s["false_confident_on_should_refuse"]
        return 3 * wrong + s["abstained_on_answerable"] * s["answerable"]

    curve = [_score(dev, t, guards=False) for t in THRESHOLDS]  # threshold chosen BEFORE the guards existed
    chosen = min(curve, key=lambda s: (cost(s), s["threshold"]))["threshold"]
    by_cat: dict[str, dict] = {}
    for cat in sorted({r["category"] for r in rows}):
        part = [r for r in rows if r["category"] == cat]
        outs = [_outcome(r, 0.0, guards=False) for r in part]  # raw ranking quality, original behaviour
        by_cat[cat] = {
            "n": len(part),
            "top1_correct": sum(o["top1_correct"] for o in outs),
            "top3_correct": sum(o["top3_correct"] for o in outs),
            "confident_at_chosen_threshold": sum(_outcome(r, chosen)["confident"] for r in part),
        }
    return {
        "queries": len(rows), "dev_queries": len(dev), "test_queries": len(test),
        "baseline_original_behavior": _score(rows, 0.0, guards=False),
        "threshold_only_dev": _score(dev, chosen, guards=False),
        "threshold_only_heldout_test": _score(test, chosen, guards=False),
        "chosen_threshold_from_dev": chosen,
        "final_with_threshold_and_guards_all": _score(rows, chosen),
        "by_category": by_cat,
        "threshold_curve_dev": curve,
        "failures_at_chosen": [
            o for o in (_outcome(r, chosen) for r in rows)
            if (o["confident"] and not o["top1_correct"]) or (o["answerable"] and not o["confident"])
        ],
    }
