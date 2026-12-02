# 7. System card (draft, package item E)

**System:** Citi Bike Rebalancer &nbsp;|&nbsp; **Version:** A3 draft (commit recorded in `docs/a3/results/*.json`) &nbsp;|&nbsp; **Course:** CSCI 4150, Fall 2026 &nbsp;|&nbsp; **Live app:** https://citi-bike-rebalancer.vercel.app &nbsp;|&nbsp; **Code:** https://github.com/gavinc1225/Citi-Bike-Rebalancer

## Intended use

Help a **rider in Jersey City or Hoboken** decide which Citi Bikes to move and where, so that stations about to overflow lose bikes and stations about to run empty gain them, for the least walking and riding. It is a **decision aid** shown on a map with step-by-step moves. It also supports a **replay** of September 2026 for explaining and evaluating the method.

## Out-of-scope use (do not use for)

- Dispatching vehicles or staff, or any operator decision, without human review (**van mode is untested**).
- Any area other than the 108 Jersey City / Hoboken stations, or dates outside Sept 2026 in replay mode.
- Safety-critical routing: paths are display-only, drawn by a public routing demo that returned *car* routes for foot and bike requests (risk R11).
- Planning for weekends, holidays or off-peak hours **without checking the station** first (plans there were helpful about 1 time in 3).
- Inferring anything about individual riders (the system has none of that data).
- Generating text advice with a language model (none is used).

## Data and knowledge sources

| ID | Source | Content | Status / scope |
|---|---|---|---|
| S1 | Citi Bike System Data, Jersey City file for Sept 2026 | 106,617 trips, start and end station, times; no rider identifiers | Verified publisher; JC/HB; Sept 2026. In live mode used **only as a labelled historical demand prior** |
| G1 | Citi Bike GBFS `station_information` | Station ids, capacity, location | Official feed; refreshed every 6 h in the app |
| G2 | Citi Bike GBFS `station_status` | Bikes, free docks, service flags, last report, per station | Official feed; must be under 5 min old to be used; typical lag about 84 s |
| K1 | Landmark alias table | 8 hand-written mappings (e.g. "hoboken terminal") | Team-maintained |
| K2 | Station roles | k-means clusters from S1 | Display only |

Terms: Citi Bike publishes its data under its own licence agreement and credits the feed to Citi Bike / Lyft; the team must confirm the terms before any wider release. Map tiles © CARTO / OpenStreetMap contributors.

## How it works (one paragraph)

The Sept 2026 trips are summarised into the average net flow of bikes (arrivals minus departures) per station, hour and day type. For a live request the system reads each station's current bikes, free docks and capacity from the live feed, adds the expected net flow for the next 1-4 hours, and marks a station **will overflow** or **will run empty** only if the result leaves a 3-bike margin, never asking for more bikes than are present or docks that are free. A greedy planner then picks, move by move, the pickup-and-dropoff pair with the best helpfulness per minute (walking 5 km/h, riding 12 km/h, within a 1 km walk of the rider's current position). Text explanations come from templates filled with these numbers.

## Models and methods

Historical mean (statistic); gradient boosting with Poisson loss (supervised regression, optional, Sept 24-30 only); k-means, k = 3 (unsupervised); character n-gram TF-IDF with cosine similarity plus an alias table (classical retrieval, no embeddings); value-per-minute greedy search (and 2-opt for the untested van mode); a metadata eligibility rule. **No neural network, LLM or RAG.**

## Performance and evaluation evidence (held-out Sept 24-30)

| Question | Result | File |
|---|---|---|
| Forecast error, weekday 7-10 am (bikes per station) | no-change 6.39, average **2.79**, boosted **2.64** | `e1_forecast.json` |
| Forecast on the Sept 26-28 demand drop | no-change **beats** both models (1.72 vs 2.06 / 2.05) | `e1_forecast.json` |
| Helpful-move rate, weekday AM, vs nearest-first | **95.8%** [94.7, 96.8] vs 72.8% | `e3_planner.json` |
| Helpful-move rate, weekday PM / Sept 28 / weekends | 64.3% / 76.2% / **33%** (leave-one-day-out) and 6% (Sept 26-27) | `e3_planner.json` |
| Empty plans | 30% on weekday mornings; 100% for start points 1-2 km from surplus | `e3_planner.json` |
| Out-of-area search answered confidently | **0 of 10** (was 9 of 10) | `e5_geocode.json` |
| Boundary and fault-injection tests | 39 of 39 pass | `e6_boundaries.json` |
| Live stock prediction vs "nothing changes" | **preliminary**; see Section 3b | `e4_live.json` |

## Known limitations

- One month of data (Sept 2026) is applied in December; October/November files were not yet published. Holidays other than Labor Day are not modelled.
- The forecast does not know the day's overall demand level; it misses shocks (F1).
- Planning favours well-connected hubs: Hoboken received 16% of planned moves for 38% of the imbalance (F4).
- Live prediction accuracy has been measured only over hours (preliminary).
- Observed live stock changes also include Citi Bike's own rebalancing, which the forecast does not model.
- Walking and riding speeds are fixed assumptions; hills, weather, darkness and accessibility are ignored; e-bikes and classic bikes are not distinguished.
- Drawn street paths follow car routing.
- The search test set was written by the team; the guards were tuned after seeing its failures.

## Risks and mitigations (summary; full register in Section 2)

Demand shocks and seasonal drift (restrict, monitor); capacity-blind need (fixed in live mode); weekend reliability (restrict); uneven service (document, A4 fix); over-confident search (fixed); stale or missing live data (fixed, monitor); location privacy to third-party map services (document, A4 option); misuse as dispatch software (restrict).

## Responsible-use guidance

1. Treat every plan as a suggestion. **Check the station's real count** (on the dock or in the Citi Bike app) before moving a bike, especially when the app says *Lower confidence*.
2. Do not use the system to direct staff or vehicles.
3. If search says "unsure" or "outside the area", choose a station yourself or tap the map.
4. If live data is unavailable, the app switches to the September replay and says so; do not read replay results as current conditions.
5. Do not draw conclusions about neighbourhoods or riders from where the planner sends people: it does not cover all areas evenly.

## Human oversight, privacy and maintenance

Oversight points, refusals and logging are in Section 5. Privacy: no accounts, cookies or analytics; the start point is not stored or logged by us, but the browser sends it to the public OSRM routing server and map-tile provider. **Owners (from the Hybrid AI studio):** field verifier Fatima, update owner Ryo, review trigger Gavin. Re-run `python -m evaluation.run_eval` whenever the data month, the feed, or the planner changes.

## Version history

A2: replay planner, forecast, roles, search. A3: live GBFS inventory, inventory-aware need, source eligibility, search confidence and guards, reliability notices, structured logging, deployment on Vercel, formal evaluation.
