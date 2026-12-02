# A. A3 dossier snapshot

Curated evidence from the project dossier that supports the risk, evaluation, failure, red-team and readiness claims. Only items used in this review are included.

| # | Evidence | Where it lives | Supports |
|---|---|---|---|
| D1 | **Station-identity experiment (A2, Sept 25).** Matching 812 renamed, slightly moved stations: name-embedding top-1 88.8% (78.0% on numbered-street names); nearest coordinates 100%; embeddings' errors were silent and 1.8 km away at the median. Decision: **identity from identifiers/coordinates, not names**. | Dossier main doc (`Dossier main doc.pdf`) | A3 uses the GBFS `short_name` equals the trip-data station id (108 of 108 matched); search failure analysis (F5): similarity scores are not probabilities |
| D2 | **A2 forecaster table.** 7-10 am MAE: no-change 4.81, average 2.39, boosted 2.32, neural net 2.31 (neural net rejected). | A2 evidence review; reproduced by `pipeline/evidence.py` and `tests/test_pipeline.py` | E1 baseline; the A3 numbers extend it by slice and day type |
| D3 | **A2 planner replay.** 272 vs 208 useful moves of 300 (value-per-minute vs nearest-first). | `app/replay.py`; `tests/test_planner.py` | E3 (restated more carefully in F4) |
| D4 | **Hybrid AI studio (Nov).** Metadata eligibility rule (status current, authority verified, scope matches); decision **MODIFY**; owners: field verifier Fatima, update owner Ryo, review trigger Gavin; known risk: over-filtering when metadata is missing. | Studio handout (`CSCI4150_Hybrid_AI_Apply_Evaluate_Project_Handout`) | `app/sources.py`; E7; oversight owners (Section 5) |
| D5 | **Formal evaluation mini-lab (Nov 17).** Accuracy trap, leakage (random rows vs unseen groups), robustness to meaning-preserving changes, evaluation template. | Mini-lab notebook | Temporal split and baselines (E1); rare-event metrics (E4); perturbed-query tests (E5) |
| D6 | **GBFS feed probe (Dec 2).** Public feed reachable, ttl 60 s, 2,519 stations in the feed, **108 of 108** of ours matched; typical lag about 84 s. | `docs/a3/data/gbfs_snapshots.jsonl`; `e4_live.json` | Live layer design; R9 |
| D7 | **A3 evaluation results** E1-E7, regenerable with one command. | `docs/a3/results/*.json` | Sections 3, 4, 8 |
| D8 | **Test suites.** 91 tests in total (52 from A2 plus 39 for live mode and boundaries). | `backend/tests/` | Section 5 boundaries |
| D9 | **Screens.** Live plan with reliability notice; annotated AI-methods diagram from A2. | `docs/a3/img/live-plan.jpg`; `docs/ai-methods-diagram.png` | Section 1 |
| D10 | **OSRM probe.** Foot, bike and driving requests returned the same path length and time (2,913 m; 343 s). | Section 2, R11; Section 6B, B15 | Risk R11 |

**Gaps in the dossier.** The A2 experiment script (`research/experiments.py`) and its `results.json` are not in the repository; the A2 numbers above were **reproduced** by this repository's own pipeline and match. The cross-team red-team notes are pending (Section 6A).
