# 4. Failure analysis

Failures are grouped into seven patterns. Each states the evidence, what it reveals about the system, and the response (details in Section 8).

## F1. The forecast assumes a normal day (distribution shift and demand shocks)

**Evidence.** On Sept 26-28 (an unexplained fall in riders: 1,401, 652 and 2,430 trips against about 4,000 on normal weekdays) the "no change" baseline beat both models on the morning peak (MAE 1.72 vs 2.06 and 2.05; E1). Plans for Sept 28 helped 76% of the time, against 96% on normal weekday mornings (E3). Weekends are hard even without the shock: only 33% of moves helped on Sept 12, 13, 19 and 20 when each day was forecast from the other weekends (E3, leave-one-day-out); on Sept 26-27 it was 6%. The weekday forecast also gives the same answer every day: Grove St PATH is forecast +77.9 every weekday morning, while the actual figure was +54 on Sept 25, +51 on Sept 28 and +89 on Sept 29.

**What it reveals.** The forecast encodes the *shape* of a day (when and where bikes move) but has no signal for the *level* of demand on a given day, such as weather, events or an outage. Our test week had 3 anomalous days out of 7, so the headline numbers depend on how much the shock is allowed to count. The shortfall is a forecasting problem, not a planning one: an oracle planner given the real flow helps 100% of the time (E3b).

**Response.** Plans for weekends, holidays and off-peak hours carry a "Lower confidence" notice with the measured rate (R1, R4: *restrict*). Live inventory (F3) replaces guessing with knowing for the next few hours. A day-level demand signal and a refit on October/November data (not yet published) are A4 work.

## F2. Errors concentrate at high-volume stations, and differ by station role

**Evidence.** Mean error is 4.54 bikes for the busiest third of stations against 1.05 for the quietest (E1), though relative error is lowest at the busiest (0.39 vs 0.56). The four largest weekday-AM errors were all Commuter hubs, three of them on Sept 28 (River St & 1 St forecast 51.4 vs actual 12; Grove St PATH 77.9 vs 51; Bergen Ave & Sip Ave 28.7 vs 9; and Grove St PATH 77.9 vs 54 on Sept 25). By role, 6.8% of planned pickups at hubs lacked a real surplus, against 21.8% at Residential sources and 26.9% at Mixed stations (E3).

**What it reveals.** The stations that matter most for rebalancing are also where one wrong forecast moves the most bikes. Hubs are the most predictable *in relative terms* and the most costly *in absolute terms*. The A2 decision to use roles for display only still stands, but role could carry a confidence signal.

**Response.** Capacity and live-stock caps limit the damage (F3); monitor (R7).

## F3. Capacity-blind need (the problem live data was meant to solve)

**Evidence.** The two largest hubs have forecast net flows larger than their capacity (Grove St PATH +77.9 vs 42 docks; River St & 1 St +51.4 vs 24; E2). On the latest live snapshot, flow-only planning called many stations surplus that hold fewer bikes than it asked for, and labelled far more stations "surplus" than inventory-aware need does (E2b table, Section 3b).

**What it reveals.** A flow forecast says what *will happen*; a rebalancing plan needs what *can be moved*. Without stock and capacity, the planner confidently routes a rider to pick up bikes that are not there.

**Response.** **Fixed in live mode**: need is capped by bikes present and free docks (property-tested over 5,000 random stations). Replay mode remains flow-only, labelled as a historical simulation.

## F4. The planner trades coverage for precision (and the A2 claim needs a more careful wording)

**Evidence.** On weekday mornings value-per-minute is more precise (95.8% [94.7, 96.8] vs 72.8%) and produces more helpful moves per hour (5.4 vs 4.3), but returns **no plan for 30%** of start points because no surplus station lies within the 1 km walk limit (100% for fringe points), so it gives *fewer* helpful moves per plan (6.69 vs 7.28; E3). Of the 3,298 moves that did not help (33% of 9,943 planned in the four test-week scenarios), the cause was mostly a forecast surplus that never materialised at the pickup (1,886 endpoint failures), then a deficit that never materialised at the dropoff (1,288), then pickups already used up by an earlier move in the same plan (618) or dropoffs already filled (254); some moves fail at both ends.

**Equity.** Hoboken holds 38% of the real imbalance and receives 16% of the planned moves; 22 of 35 stations with a mean deficit of 5+ bikes were never chosen as a destination (E3).

**What it reveals.** Greedy per-rider value-per-minute is a good *personal* strategy and a poor *coverage* strategy: it keeps choosing the same well-connected hubs. The 1 km walk limit makes it precise but silent for riders far from surplus.

**Response.** Empty plans are explained rather than hidden (R6: *document*). The claim is restated as "more helpful moves per minute travelled" (true), not "more helpful moves per plan" (false). Coverage-aware scoring is A4 work (R5).

## F5. Over-confident location search

**Evidence.** The original search answered 9 of 10 queries that should be refused (Times Square, Penn Station, "123 main street newark", even the nonsense "pizza") and was confidently wrong on 2 of 40 valid queries ("city hall hoboken" returned Jersey City's City Hall). The most dangerous cases were queries that *contain* a station name but name another place: "washington st brooklyn" matched Washington St at a score of 0.82, higher than many correct matches (E5).

**What it reveals.** Character-n-gram similarity measures spelling overlap, not meaning, and its score is not a probability: wrong matches overlap in score with correct ones, as the A2 embedding experiment also found for names (the same lesson, a different method). A single threshold cannot separate them, so we need guards that encode knowledge the vectors lack (other cities exist; "Hoboken" means HB stations).

**Response.** **Fixed**: confidence threshold (0.7, chosen on a dev split), out-of-area guard, city hints; low-confidence matches need an explicit click. Remaining: 12.5% of valid queries show as "unsure" (4 of those 5 still have the right station first). Independent test queries are needed (R8).

## F6. The eligibility rule can over-filter, and does not check relevance

**Evidence.** Re-running the team's five studio cases against the real registry (E7): the rule excluded archived, wrong-scope and unverified sources as designed (cases 2-4), but in case 5 it excluded the **correct** source because its status field was blank (false exclusion), and in case 2 the next eligible source (trip data) did not answer a question about the operating report.

**What it reveals.** Metadata is only as good as whoever maintains it (failure codes S4 over-filtering and S6 maintenance in the course's scheme), and a rule about *authority* says nothing about *relevance*.

**Response.** Named owners for metadata (Section 5). The deployed system uses a fixed source list rather than retrieval, so off-topic promotion cannot occur today; if retrieval is added, a relevance floor is required (R14: *document*).

## F7. Live data is real-world data: lagged, partial, and sparse at some hours

**Evidence.** The feed was about 80-100 s behind our request time in every recorded snapshot (not the "about 5 seconds" a feed's refresh rate might suggest), stations can stop reporting or go offline, and at midday there are few actionable stations: on the live snapshots we ran, 6-8 stations were about to overflow, so many start points get short or empty plans ("No station within 1 km of you is about to overflow"). Fault injection (stale feed, unreachable feed, half the system offline, missing timestamps) all produced the intended refusals or exclusions (E6, E7).

**What it reveals.** "Knowing" the current counts removes one source of guessing but introduces data-quality, availability and timing dependencies, and it does not remove the demand-forecast uncertainty about the next few hours (F1). Live prediction quality is **not yet established** (E4 is preliminary).

**Response.** Strict freshness limit (5 min), per-station exclusion (30 min), fallback to replay, visible "N stations skipped", and the live evaluation extended over days (Section 8).
