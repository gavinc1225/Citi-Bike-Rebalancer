# Citi Bike Rebalancer

**Which bikes should I move, and where?** Pick a spot in Jersey City or Hoboken, and the app plans the moves that fix the most station imbalance per minute you travel. It reads Citi Bike's **live station feed**, so it knows how many bikes and free docks each station has right now, and combines that with September 2026 trip patterns to predict which stations will overflow or run empty.

### 👉 [Open the app: citi-bike-rebalancer.vercel.app](https://citi-bike-rebalancer.vercel.app)

[https://drive.google.com/file/d/1qqKfmSBgIQv-jCqzhTjbCnNdfoK8e-5f/view](https://drive.google.com/file/d/1qqKfmSBgIQv-jCqzhTjbCnNdfoK8e-5f/view)

Nothing to install. It works in any browser, on desktop or phone.

[![Live mode: a plan from Exchange Place](docs/a3/img/live-plan.jpg)](https://citi-bike-rebalancer.vercel.app)

Switch to **Replay Sept 2026** to see the original replay, which can be scored against what really happened:

![Replay mode: 10 moves from Grove St PATH](docs/img/plan.jpg)

## How to use it

<table>
<tr>
<td width="33%" align="center"><img src="docs/img/search.jpg" alt="Search box with suggestions"><br><b>1. Say where you are</b><br>Search, use GPS, or tap the map</td>
<td width="33%" align="center"><img src="docs/img/mobile.jpg" alt="Planned route on a phone" width="70%"><br><b>2. Find best moves</b><br>Follow the numbered route</td>
<td width="33%" align="center"><img src="docs/img/station.jpg" alt="Station details sheet"><br><b>3. Tap any station</b><br>See its forecast and daily pattern</td>
</tr>
</table>

🔵 **Will overflow** (live) / surplus (replay): pick a bike up  🔴 **Will run empty** / deficit: drop one off  ⚪ **OK** / balanced

## How it works

```mermaid
%%{init: {"theme": "neutral"}}%%
flowchart LR
    T[("106,617 trips<br>Sept 2026")] --> F["Forecast<br>bikes in / out per station"]
    G[("Live Citi Bike feed<br>bikes, docks, capacity")] --> E{"Eligible?<br>fresh, verified, in scope"}
    E -- yes --> L["Need per station<br>capped by real stock"]
    E -- "no: stale or down" --> R["Fall back to<br>Sept replay"]
    F --> L
    L --> P["Planner<br>best move per minute"]
    R --> P
    Y["Your location"] --> P
    P --> M["Map + step list<br>+ reliability notice"]
```

The live feed updates about once a minute and arrives roughly 1–2 minutes behind. Details are in the [A3 report](docs/a3/CSCI4150_A3_Citi_Bike_Rebalancer.pdf).

## The AI inside

![Each AI method, shown on the live app](docs/ai-methods-diagram.png)

| # | Method | Type |
|---|---|---|
| 1 | Location search | Classical NLP: alias table + TF-IDF |
| 2 | Demand forecast | Regression (historical average, gradient boosting) |
| 3 | Surplus / deficit labels | Threshold classification |
| 4 | Move planner | Greedy search |
| 5 | Station roles | k-means clustering |
| 6 | Hindsight check | Evaluation on held-out data |
| 7 | Plan explanations | Templates (no LLM) |
| 8 | LLM / RAG | Not used, on purpose |

## Results (held-out week, Sept 24–30)

On weekday mornings, **95.8%** of planned moves helped, against **72.8%** for nearest-first (106 start points). Weekends are much weaker (about 1 in 3), so those plans carry a *Lower confidence* notice.

```mermaid
%%{init: {"xyChart": {"width": 640, "height": 260}, "themeVariables": {"xyChart": {"plotColorPalette": "#276EF1"}}}}%%
xychart-beta
    title "Useful moves out of 300 (higher is better)"
    x-axis ["Value per minute (ours)", "Nearest first"]
    y-axis "Useful moves" 0 --> 300
    bar [272, 208]
```

```mermaid
%%{init: {"xyChart": {"width": 640, "height": 260}, "themeVariables": {"xyChart": {"plotColorPalette": "#8F8F8F"}}}}%%
xychart-beta
    title "Forecast error, 7-10 am (lower is better)"
    x-axis ["No change", "Average (default)", "Boosted", "Neural net"]
    y-axis "Mean abs. error (bikes)" 0 --> 5
    bar [4.81, 2.39, 2.32, 2.31]
```

## Safety and honesty

| The app will... | Because |
|---|---|
| Refuse live data older than 5 minutes and say so | Stale counts send riders to empty stations |
| Never ask for more bikes than a station holds, or more docks than are free | Found in testing: Grove St PATH was forecast +78 but holds only 42 |
| Refuse out-of-area searches ("times square") | The original search answered 9 of 10 with a station; now 0 of 10 |
| Show a *Lower confidence* notice on weekends and off-peak plans | Only about 1 in 3 of those moves helped |
| Never log your location | Checked by a test |

It is an advisory tool: check the station before moving a bike, and don't use it to dispatch vehicles (van mode is untested).

## Live station state engine

Live mode now runs one engine from a single clock (`as_of`): the newest trip month gives 15-minute history profiles, the live GBFS feed gives the starting point (after data checks), and a 200-run whole-day simulation bounded by each station's real capacity gives a decision for every station: **Will run out**, **Will fill up**, **Has spare** or **Leave alone**. The planner picks moves by value per minute, scored by how many missed trips they avoid today. The map, station cards and plan all read the same numbers, and a consistency check blocks any station whose numbers disagree.

- **Commute mode** (Plan tab, Live now only): enter where you are and where you're going, pick how many extra minutes you'll accept (default +5), and get up to 3 moves on your way (take a bike from a station with spare bikes, drop it at one that will run out) that avoid the most missed trips today. It shows the extra time and missed trips avoided; it cannot see Citi Bike's points or payouts.
- Thresholds live in `config/engine.yaml`. Changing a default is a team decision.
- `cd backend && uv run python -m app.collector` records snapshots (every 60 s) so today's pace can be measured; without it (e.g. on Vercel) pace stays "typical".
- `make audit` writes `reports/feed_audit.md`; `uv run python ../research/eval_live.py` writes `reports/eval_live.md`. Live-alert evaluations wait for 5+ days of snapshots.

## Evaluation and risk review (A3)

The full course report, with the risk register, failure analysis, system card and readiness decision, is in [`docs/a3/`](docs/a3/README.md): [CSCI4150_A3_Citi_Bike_Rebalancer.pdf](docs/a3/CSCI4150_A3_Citi_Bike_Rebalancer.pdf). Regenerate every number with `cd backend && uv run python -m evaluation.run_eval`.

## More screens

<table>
<tr>
<td width="50%"><img src="docs/img/activity.jpg" alt="Activity tab with charts and map playback"><br><b>Activity</b>: daily trips, hourly pattern, and a playback of the whole day</td>
<td width="50%"><img src="docs/img/evidence.jpg" alt="Evidence tab with result tables"><br><b>Evidence</b>: the numbers behind every design choice</td>
</tr>
</table>

## How it's hosted

```mermaid
%%{init: {"theme": "neutral"}}%%
flowchart LR
    G["Push to main<br>on GitHub"] --> V["Vercel builds<br>automatically"]
    V --> W["Map + charts<br>(static site)"]
    V --> A["/api/*<br>(Python function)"]
    W --> L(["citi-bike-rebalancer.vercel.app"])
    A --> L
```

The app is hosted on Vercel and redeploys itself on every push to `main`. The API is a small Python function that reads a pre-built data file (`backend/app/runtime_data/runtime.json.gz`), so the live site needs no database and no setup.

<details>
<summary><b>For developers: rebuild the data or run it on your own machine</b></summary>

Needs Python 3.11+, [uv](https://docs.astral.sh/uv/) and Node 20+. Put the [trip data](https://s3.amazonaws.com/tripdata/index.html) at `data/JC-202609-citibike-tripdata.csv`.

```bash
make setup
```

```bash
make data
```

```bash
make dev
```

`make data` rebuilds the data file; commit it and push to update the live site. `make dev` runs a local copy at http://localhost:5173. No `make`? Use `python tasks.py setup`, `data` and `dev`.

</details>

## Good to know

- Sept 26–28 had a big, unexplained drop in riders. The app shows it rather than hiding it.
- Street paths come from the public OSRM server, which uses car routing. Planning uses straight-line distance.
- Van mode is new and untested. No API keys, no paid services, no LLM calls.
