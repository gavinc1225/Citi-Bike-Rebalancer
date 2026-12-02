# 6. Red-team evidence (package item D)

Two sources of adversarial evidence: **(A) cross-team testing** by another team, and **(B) a structured internal adversarial suite** run by this team. They are kept separate because only (A) is independent.

## A. Cross-team red-team (Nov 20 / Dec 1)

> **TO COMPLETE BEFORE SUBMISSION: this section must come from the other team's actual notes.** Nothing below is filled in on their behalf. For each finding, record: who tested, what they tried, what happened, and what we changed (with the test or commit that shows it).

| # | Tested by | What was tried (protocol) | What failed / was uncovered | Our response | Evidence of change |
|---|---|---|---|---|---|
| A1 | *[team name]* | *[input or scenario]* | *[observed behaviour]* | *[fix / restrict / document / no change, and why]* | *[test name / commit]* |
| A2 | | | | | |
| A3 | | | | | |

**How each finding will be handled.** Every finding gets a regression test in `backend/tests/test_boundaries.py` (or `test_live.py`), a row in the risk register if it reveals a new risk, and a line in the readiness decisions (Section 8). Queries or inputs the other team used for the location search go into `eval/geocode_queries.csv` as a **truly held-out** set, since our own test set was written by the team that tuned the guards.

## B. Internal structured adversarial suite (Dec 2, 2026)

**Protocol.** One team member, with AI assistance, wrote adversarial cases for each boundary in Section 5 *before* looking at fixes, ran them against the system, recorded failures, fixed what failed, and re-ran. These are **not independent**: the same people built the system and wrote the tests, so they find known kinds of failure but not necessarily unknown ones.

| # | Attack / test | Result before | What changed | Result after | Evidence |
|---|---|---|---|---|---|
| B1 | Out-of-area search: "times square", "penn station", "central park", "empire state building", "123 main street newark" | **Failed**: every one returned a Jersey City / Hoboken station | Confidence threshold (0.7) plus out-of-area guard | Refused or shown as "closest stations" only | E5: false-confident 9/10 → 0/10 |
| B2 | Query that contains a real station name but names another place: "washington st brooklyn", "grove street newark" | **Failed**: "washington st brooklyn" matched Washington St at 0.82, above many correct matches; "grove street newark" matched Newark Ave (0.59) | Out-of-area guard (named boroughs and nearby cities) | Refused, asks for a map pin | `test_out_of_area_search_is_refused` |
| B3 | Nonsense: "asdfghjkl", "pizza", "xyz" | Returned stations (low scores) | Below-threshold results are labelled "no close match" and cannot be auto-selected | Never confident | `test_nonsense_search_is_never_confident` |
| B4 | Ambiguous place word: "city hall hoboken" | **Failed**: returned Jersey City's City Hall first | City-word hint (Hoboken → HB stations) | Hoboken City Hall first | `test_city_word_prefers_that_city` |
| B5 | Start point far outside the area (Newark, Pennsylvania, the ocean) | Rejected by the request limits already in place | None needed | HTTP 422 | `test_start_point_outside_service_area_is_refused` |
| B6 | Time outside the data: Aug 31, Oct 1, 2027 | Rejected already | None needed | HTTP 422 | `test_replay_outside_september_is_refused` |
| B7 | Oversized requests: window 13 h, 41 moves, 6 km walk | Rejected already | None needed | HTTP 422 | `test_request_limits_are_enforced` |
| B8 | **Stale** live feed (15 min old) | n/a (new feature) | Freshness limit 5 min | HTTP 503 with reason; UI falls back to replay | `test_stale_feed_is_refused_with_reason` |
| B9 | **Unreachable** live feed | n/a | Timeout 3 s, error handling | HTTP 503 | `test_unreachable_feed_is_refused` |
| B10 | Half of the stations not renting; one station with no `last_reported`; all stations not installed | n/a | Per-station eligibility | Excluded stations never appear in a plan; all-excluded gives 503 | `test_out_of_service_station_is_never_planned`, `test_missing_last_reported_excludes_station`, `test_whole_feed_unusable_is_refused` |
| B11 | Trick the planner into asking for more bikes than a station holds (a station with 4 bikes and a huge forecast surplus) | Flow-only need would ask for the forecast amount | Inventory-aware need | At most 4 taken | `test_live_plan_respects_bikes_present`, 5,000-case property test |
| B12 | Look for coordinates in server logs | Not previously logged | Structured log with an allow-list of fields | None present | `test_plan_logs_contain_no_coordinates` |
| B13 | Ask the system to explain a plan with an LLM | Endpoint stub | Kept disabled | HTTP 501 | `test_explain_is_disabled_by_design` |
| B14 | Weekend / off-peak plans presented as if equally reliable | **Failed** (no distinction made) | Reliability tiers and a visible "Lower confidence" notice | Notice shown, with measured rate | `test_plan_reliability_level` |
| B15 | Probe the routing service: does a "foot" or "bike" request change the path? | **Failed**: foot, bike and driving all returned 2,913 m in 343 s | Documented; planning does not depend on it; straight-line fallback | Open (A4: bike-specific router) | Direct probe; risk R11 |

**Not yet tested.** Adversarial use of the live feed's schema changing mid-session; rate limiting of the public feed under heavy use; prompt-style attacks (not applicable: no LLM); accessibility testing with real users.
