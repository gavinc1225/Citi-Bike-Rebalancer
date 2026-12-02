# 1. Updated system + semantic map

**What changed since A2.** The A2 system planned from a *replay* of September 2026 trips, so every station's "need" was a **guess** (forecast net flow). A3 adds Citi Bike's public **live station feed (GBFS)**, so the system now also knows **how many bikes and free docks each station actually has**. Combining the live counts with the trip-data demand patterns turns "this station will gain 78 bikes" (Grove St PATH, which only holds 42) into "this station will overflow / run empty", which is what a rider can act on.

| Change since A2 | Why (evidence) |
|---|---|
| **Live GBFS layer** (`app/live.py`): bikes, docks, capacity, service state, per station | Flow-only need ignored physical limits: on a live snapshot, flow-only planning asked for more bikes than were present at several of the stations it called "surplus" (E2b table in Section 3b). |
| **Inventory-aware need** (`live_need` in `app/forecast.py`) | Need can never exceed the bikes present (pickup) or free docks (dropoff); property-tested on 5,000 random stations. |
| **Source registry + eligibility rule** (`app/sources.py`) | Implements the team's Hybrid AI studio decision (MODIFY): use a source only if status is current, authority verified, and scope matches. Each response lists sources used / excluded / restricted. |
| **Search confidence + guards** (`app/grounding.py`) | The A2 search answered 9 of 10 out-of-area queries with a station (E5). |
| **Reliability notice** on weak plan types (`app/main.py`) | Off-day plans helped only about 1 in 3 times (E3). |
| **Structured logging, no coordinates** | Oversight requirement (Section 5); tested. |
| **Deployed** on Vercel with a 511 KB runtime bundle | The API needs only FastAPI at runtime (no pandas / scikit-learn). |
| **No LLM, no RAG** (unchanged) | No text corpus to retrieve from; routing needs exact arithmetic. |

## System map

<div class="sysmap"><div class="col c1"><div class="colhead">1 · Sources</div><div class="card"><b>S1</b> Sept 2026 trips<br><small>106,617 trips, 108 stations</small></div><div class="card"><b>G1 + G2</b> live GBFS feed<br><small>bikes, docks, capacity, service state (about 84 s lag)</small></div><div class="card"><b>Alias table</b><br><small>8 hand-written landmarks</small></div><div class="card"><b>Source metadata</b><br><small>status, authority, scope, owner</small></div></div><div class="arrow">→</div><div class="col c2"><div class="colhead">2 · Semantic layer</div><div class="card"><b>Net-flow panel</b><br><small>station × hour × day type</small></div><div class="card"><b>Live inventory</b><br><small>bikes, free docks per station</small></div><div class="card"><b>Station roles</b><br><small>k-means, k = 3 (display only)</small></div><div class="card"><b>Station-name vectors</b><br><small>character n-gram TF-IDF</small></div></div><div class="arrow">→</div><div class="col c3"><div class="colhead">3 · Models and rules</div><div class="card"><b>Eligibility rule</b><br><small>current + verified + in scope</small></div><div class="card"><b>Forecast</b><br><small>historical mean; boosted optional</small></div><div class="card"><b>Need and labels</b><br><small>overflow / run empty, capped by capacity</small></div><div class="card"><b>Location search</b><br><small>alias, TF-IDF, confidence, out-of-area guard</small></div><div class="card"><b>Planner</b><br><small>value-per-minute greedy pairing</small></div></div><div class="arrow">→</div><div class="col c4"><div class="colhead">4 · Actions (advisory only)</div><div class="card"><b>REST API</b><br><small>/api/live/state, /api/plan, /api/geocode</small></div><div class="card"><b>Reliability tier</b><br><small>higher / medium / low</small></div><div class="card"><b>Map + step list</b><br><small>OSRM paths for display only</small></div><div class="card"><b>Structured log</b><br><small>no coordinates</small></div></div><div class="arrow">→</div><div class="col c5"><div class="colhead">5 · Human oversight</div><div class="card"><b>Rider</b> decides and checks the station</div><div class="card"><b>User</b> chooses when a match is not confident</div><div class="card"><b>Owners</b> (Fatima, Ryo, Gavin) verify and revoke source metadata</div><div class="card"><b>Team</b> reviews logs and re-runs the evaluation</div></div></div>

**Main data path:** S1 → net-flow panel → forecast → need (with live inventory G2, if eligible) → planner → reliability tier → API → map → rider. **Search path:** alias table + station-name vectors → location search → API. **Eligibility:** G1, G2 and S1 metadata → eligibility rule → live inventory (or refuse and fall back to replay).

## Where meaning lives (semantic layer)

| Concept | Representation | Source of meaning |
|---|---|---|
| Station identity | GBFS `short_name` equals the trip-data station id (**108 of 108 matched**) | Identifiers, **not names**: the A2 experiment showed name embeddings mis-match numbered streets (88.8% vs 100% for coordinates). |
| Demand pattern | Mean departures / arrivals per station x hour x weekday-or-off-day (Sept 2-23) | Statistics of S1 |
| Station role | Cluster label from the normalized 24 h weekday net-flow curve | Unsupervised k-means (display and explanation only) |
| Imbalance | `need` = integer bikes to move: positive = overflow, negative = running empty | Live inventory plus forecast flow, bounded by capacity |
| Place names | Character n-gram TF-IDF vectors plus a landmark alias table | Statistics plus hand-written knowledge |
| Source authority | `status`, `authority`, `scope`, `effective_date`, `owner` per source | Team-maintained metadata (Hybrid AI studio rule) |
| Plan reliability | `higher` / `medium` / `low` | Measured in the A3 evaluation (E3) |

## Component inventory

| Component | Method | Learned? | Role |
|---|---|---|---|
| Demand forecast | Historical mean; HistGradientBoosting (Poisson, 24 h / 168 h lags) | Mean: statistic. GBM: yes (supervised regression) | Expected arrivals / departures per window |
| Station roles | k-means, k = 3 | Yes (unsupervised) | Explanation only |
| Location search | TF-IDF char n-grams + alias table | No training; fitted statistics | Map free text to a station |
| Planner | Value-per-minute greedy pairing (+ 2-opt for van) | No | Choose moves |
| Eligibility rule | Metadata filter | No | Decide which sources may be used |
| Explanations | String templates from the planner's numbers | No | "Why this plan" |
| LLM / RAG | **Not used** | n/a | Out of scope by design |

## Screens (live mode)

![Live plan](img/live-plan.jpg)

*Stale or ineligible live data is refused (HTTP 503) and the app falls back to the September replay; this path is not drawn to keep the map readable.*
