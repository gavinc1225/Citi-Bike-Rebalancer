# 3. Evaluation plan + test set

## What we claim, and what "working" means

> **We claim our system can** recommend bike-rebalancing moves that fix more station imbalance per minute travelled than a nearest-first strategy, **for** riders starting anywhere in Jersey City and Hoboken, with the most reliable results on weekday commute peaks, and that live station inventory makes its recommendations physically feasible. **We will test it using** a held-out replay of real trips from Sept 24-30, 2026 (forecasts use only Sept 2-23), 106 seeded start points plus 20 fringe points, a 50-query location-search test set, boundary and fault-injection tests, and recorded live-feed snapshots; **evaluate** forecast error against baselines, the share of planned moves that actually helped, time per helpful move, search false-confidence, and feasibility against station capacity; **and investigate failures involving** demand shocks (Sept 26-28), weekends and off-days, high-volume hub stations, start points far from surplus, uneven coverage across neighbourhoods, and stale or missing live data.

| Component | "Working" means |
|---|---|
| Forecast | Lower error than the "no change" and historical-average baselines on days it never saw; no systematic bias |
| Need and labels | Never asks for more bikes than a station holds, or more docks than are free |
| Planner | Higher helpful-move rate and more helpful moves per hour than nearest-first, with a confidence interval; empty plans are explained |
| Location search | Never presents an out-of-area or nonsense query as a confident match; correct on valid queries |
| Live feed handling | Stale, missing or offline data is refused or excluded and reported |
| Eligibility rule | Unsafe sources excluded, and false exclusions counted |
| Live prediction | Beats "nothing changes" (persistence) at 30-60 min (**preliminary**) |

## Test sets and design choices

| Test set | Contents | Design notes |
|---|---|---|
| **Held-out replay** | Sept 24-30, 2026, all 108 stations (7 days; 5 weekdays, 2 weekend days; Sept 26-28 is an unexplained demand drop) | **Temporal split**: forecasts see only Sept 2-23, so there is no row-level leakage. A "usefulness" check uses the actual flow of the window. |
| **Start points** (`eval/start_points.csv`) | 6 A2 points + 100 seeded random points within about 400 m of a station + 20 fringe points 1-2 km from any station | Seed 4150, reproducible. Confidence intervals: bootstrap over start points (2,000 resamples). |
| **Leave-one-day-out weekends** | Sept 12, 13, 19, 20, each forecast from the other off-days only | Separates "weekends are hard" from "Sept 26-27 was abnormal" (both held-out weekend days of the test week fall in the demand drop). |
| **Oracle ablation** | Planner given the actual flow as its forecast | Upper bound: how much of the gap is forecasting vs planning. |
| **Location queries** (`eval/geocode_queries.csv`) | 50 queries: 8 exact, 10 abbreviations, 5 typos, 3 formatting, 6 aliased landmarks, 7 un-aliased landmarks, 1 ambiguous, 7 out-of-area, 3 nonsense | Written by the team (with AI assistance), not independent. The confidence threshold was chosen on the **dev half** (alternate rows per category) and checked on the **held-out half**; the guards were added afterwards, so the post-fix numbers are not held-out. |
| **Fault injection** (`tests/test_live.py`, `tests/test_boundaries.py`) | Fake feed: stale, unreachable, half the system offline, missing timestamps, absent capacity; out-of-range requests | 39 tests, all pass (E6). |
| **Eligibility cases** | The team's five Hybrid AI studio cases, re-run against the real registry, plus live-source and per-station cases | Same ranking in A and B; only the metadata rule differs. |
| **Live snapshots** (`data/gbfs_snapshots.jsonl`) | Station counts for all 108 stations every 2 minutes | Preliminary: hours, not weeks. |

**Metric choices.** Mean absolute error alone hides the "assume nothing happens" baseline on quiet days, so every forecast number is shown next to a no-change baseline. For the planner we report *precision* (helpful moves / planned moves), *productivity* (helpful moves per plan) and *rate* (helpful moves per hour), because a planner that returns fewer, better moves can win on one and lose on another. For rare events (a station running empty or full) we report precision and recall, not accuracy.

# 3b. Evaluation summary

| Behaviour / question | Test case or metric | Expected behaviour | Observed result | Design implication |
|---|---|---|---|---|
| **E1** Is the forecast better than doing nothing? | MAE of 3 h net flow per station, held-out week, by window and day type (`e1_forecast.json`) | Beats the no-change baseline | **Weekday AM peak:** no-change 6.39, average 2.79, boosted 2.64. **PM peak:** 4.90 / 3.01 / 2.82. **Sept 26-28 AM:** no-change **1.72** beats average 2.06 and boosted 2.05. Weekend AM: 0.88 vs 1.40 / 1.51. | Good on normal weekdays, **worse than doing nothing when demand collapses**. Added reliability tiers; live inventory is needed; monitor drift (risks R1, R2, R4). |
| **E1b** Where is the error? | MAE by station volume; worst cases | Roughly uniform | High-volume third: MAE 4.54 vs 1.05 for the low-volume third. Worst: River St & 1 St forecast 51.4 vs actual 12 (Sept 28). | Errors concentrate where the stakes are highest (R7). |
| **E2** Does flow-only need break physical limits? | Forecast weekday net vs GBFS capacity, all 108 stations | Never exceeds capacity | 2 stations (River St & 1 St, Grove St PATH: +77.9 vs capacity 42) exceed capacity in the AM and PM peaks. | The two biggest hubs are the planner's favourite targets, so the flaw matters more than 2/108 suggests (R3). |
| **E2b** Does inventory-aware need change the answer? | Latest live snapshot, both need rules | Feasible requests | See table below. | Shipped inventory-aware need for live mode (fixed). |
| **E3** Does the planner help, robustly? | 106 start points x test days, helpful-move rate with 95% CI (`e3_planner.json`) | Beats nearest-first | **Weekday AM peak:** 95.8% [94.7, 96.8] vs 72.8% [70.3, 75.4]; 5.4 vs 4.3 helpful moves per hour (11.2 vs 14.1 min per helpful move). **But** 30% of plans are empty (no surplus within 1 km), so helpful moves *per plan* are 6.69 vs 7.28. **PM peak:** 64.3% vs 45.1%. **Sept 28:** 76.2% vs 38.2%. **Weekend, leave-one-day-out:** 32.9% vs 26.7%; **Sept 26-27:** 6.3%. Oracle: 100%. | The A2 claim holds *per minute* and for *precision*, not *per plan*. Weekends are not ready (R4); equity gap (R5); empty plans (R6). |
| **E3b** Forecast vs planning: where is the gap? | Oracle and boosted ablations | | Boosted vs average: 95.4% vs 95.8% (AM), 67.7% vs 64.3% (PM), 17.0% vs 6.3% (Sept 26-27). Oracle: 100%. | The shortfall is almost all forecasting, not the planner. A better forecast is the highest-value A4 work. |
| **E3c** Who gets served? | Share of planned moves vs share of actual imbalance | Roughly proportional | Hoboken: 16% of moves vs 38% of imbalance. 22 of 35 stations with mean deficit of 5+ never chosen as a destination. | Documented; A4 coverage-aware scoring (R5). |
| **E4** Does live stock prediction beat "nothing changes"? | Predict bikes 30 / 60 min ahead from recorded snapshots (`e4_live.json`) | Lower MAE than persistence | See table below. **Preliminary.** | Do not claim live-forecast accuracy yet; extend recording (Section 8). |
| **E5** Does location search fail safely? | 50 queries; false-confident rate on 10 that must be refused (`e5_geocode.json`) | No confident answer for out-of-area or nonsense | **Before:** 9 of 10 answered with a station; 2 of 40 valid queries confidently wrong. **After (threshold + guards):** 0 of 10; 0 of 40 confidently wrong; 12.5% of valid queries shown as "unsure". Threshold alone, on the held-out half: 0 of 4 false-confident. | Fixed (R8). Add independent red-team queries as a true held-out set. |
| **E6** Do the boundaries hold? | 39 tests: refusals, fault injection, privacy, reliability tiers (`e6_boundaries.json`) | All pass | 39 passed, 0 failed. | Boundaries in Section 5 are enforced in code. |
| **E7** Does the eligibility rule help or over-filter? | 5 studio cases + 9 live cases (`e7_eligibility.json`) | Exclude unsafe sources without losing valid ones | Cases 2 and 4: the unfiltered top result was unsafe (archived / unverified) and was excluded. Case 5: the rule wrongly rejected the valid top source (blank status). Case 2: the next eligible source did not answer the question. Live: stale feed and offline stations excluded as intended. | Rule helps on authority, scope and staleness; over-filters on missing metadata; needs a relevance floor if retrieval is ever added (R14). |

<!-- include: results/live_tables.md -->
