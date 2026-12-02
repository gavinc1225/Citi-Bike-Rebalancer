# 8. Readiness decisions

## Decision for each major issue

| Issue | Decision | Why |
|---|---|---|
| Capacity-blind need (F3, R3) | **Fix** (done for live mode) | The fix is small, testable (5,000-case property test) and removes the most direct way a plan could send a rider to an empty or full station. |
| Over-confident search (F5, R8) | **Fix** (done) | False-confident answers on out-of-area queries fell from 9/10 to 0/10 with 0 of 40 valid queries confidently wrong; the cost (12.5% shown as "unsure") is acceptable because the user can still choose. |
| Stale / missing live data (F7, R9) | **Fix** (done) + **monitor** | Refusal and fallback are tested; real-world feed behaviour needs watching over days. |
| Weekend, holiday and off-peak plans (F1, R4) | **Restrict** | Helpful-move rate was 33% or lower. They stay available, with a visible "Lower confidence" notice, but are not recommended for any operational use. |
| Demand shocks and seasonal drift (F1, R1, R2) | **Restrict + monitor**; **unresolved** for December accuracy | Oct/Nov data is not published, so the September profile cannot be refreshed yet. Live inventory reduces exposure; the live recording continues. |
| Errors at high-volume hubs (F2, R7) | **Monitor** | Capacity and live-stock caps limit the harm; a hub-specific confidence signal is a candidate improvement. |
| Uneven service across neighbourhoods (F4, R5) | **Document**; fix in A4 | The planner is a per-rider tool; a coverage-aware score needs design and re-measurement, not a late patch. |
| Empty plans for riders far from surplus (F4, R6) | **Document** | Works as designed; the message is honest. |
| Eligibility over-filtering (F6, R14) | **Document** | The deployed system has a fixed source list; the failure matters only if retrieval is added. |
| Location privacy to third-party services (R10) | **Document**; A4 option | Needs a design change (self-hosted routing or opt-out). |
| Car-routed paths (R11) | **Document**; A4 fix | Display only; does not affect planning. |
| Van mode (R12) | **Restrict** | Untested; labelled; out of scope in the system card. |
| Cross-team red-team findings | **Pending: add from the other team's notes** | Section 6A must be completed; each finding needs a response and a test. |

## Required readiness claim

> ## READY WITH SPECIFIC RESTRICTIONS / CHANGES

**What the evidence supports.** On normal weekday commute peaks the planner is both precise and more efficient than nearest-first (95.8% [94.7, 96.8] vs 72.8% of moves helpful; 5.4 vs 4.3 helpful moves per hour), and almost all of the remaining shortfall is forecasting rather than planning (oracle planner: 100%). The safety boundaries (refusals, fault handling, capacity limits, privacy of logs) are enforced in code and verified by 39 passing tests. Live inventory removes the most direct source of infeasible plans (Section 3b). Search no longer presents out-of-area queries as matches.

**Why not "ready to finalize".** (1) Weekend, holiday and off-peak plans are unreliable (33% or lower) and December accuracy is unmeasured. (2) Live prediction quality rests on hours of data. (3) Service is uneven across neighbourhoods. (4) Cross-team red-team findings are not yet incorporated *(complete Section 6A)*. (5) The evidence is one month of data and a test week with three anomalous days.

**Why not "not yet ready".** The failures found are understood, bounded and communicated to the user, the highest-severity feasibility and search failures are fixed and tested, and a rider can use the system safely as an advisory tool within the restrictions above.

**Restrictions in force.** Advisory use only; no dispatch or van use; lower-confidence notice on weekend, holiday and off-peak plans; live data refused when stale; out-of-area searches refused.

## Concrete work remaining before A4

| # | Work | Closes |
|---|---|---|
| 1 | Record the live feed for at least 7 days (including a weekend) and re-run E4 against persistence; report skill and empty/full alert precision and recall with confidence intervals | R2, F7 |
| 2 | Refit demand with October/November trip data when published; add a holiday calendar; re-run E1 and E3 | R1, R2 |
| 3 | Improve off-day and shock-day forecasting (day-level demand signal, or stop recommending those plans); target at least 60% helpful moves on weekends, otherwise remove them | R4, F1 |
| 4 | Coverage-aware planner scoring; re-measure equity (target: every neighbourhood's share of moves within a factor of 2 of its share of imbalance) | R5, F4 |
| 5 | Replace the OSRM demo with a bike-specific router or add an opt-out for street paths | R10, R11 |
| 6 | Add independent red-team queries as a held-out test set for search; re-evaluate | R8 |
| 7 | Show forecast uncertainty (for example a range) on hub stations | R7 |
| 8 | Add the cross-team red-team findings, with tests, to Section 6A | Red-team |
| 9 | Confirm Citi Bike data-licence terms for the final release | R16 |
