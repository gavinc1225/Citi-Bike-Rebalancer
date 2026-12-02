# CSCI 4150 · A3 Evaluation, Risk & System Readiness Review

## Citi Bike Rebalancer

**Team:** *[Gavin · Fatima · Ryo: add full names]* &nbsp;|&nbsp; **Live app:** https://citi-bike-rebalancer.vercel.app &nbsp;|&nbsp; **Code:** https://github.com/gavinc1225/Citi-Bike-Rebalancer

### Readiness decision

> ## READY WITH SPECIFIC RESTRICTIONS / CHANGES

Advisory use only on weekday commute peaks; weekend, holiday and off-peak plans carry a lower-confidence notice and are not recommended for operations; live data is refused when stale; van mode is out of scope. Evidence: on weekday mornings **95.8%** [94.7, 96.8] of planned moves helped vs **72.8%** for nearest-first, **39 of 39** boundary and fault-injection tests pass, and out-of-area searches answered confidently fell from **9/10 to 0/10**. Not yet ready to finalize: weekend plans help only about 1 time in 3, live prediction is measured over hours, service is uneven across neighbourhoods, and cross-team red-team findings still have to be added (Section 6A). Concrete work before A4 is in Section 8.

### Our claim

**We claim our system can** recommend bike-rebalancing moves that fix more station imbalance per minute travelled than a nearest-first strategy, **for** riders starting anywhere in Jersey City and Hoboken (most reliably on weekday commute peaks), now grounded in live station inventory. **We will test it using** a held-out replay of Sept 24-30, 2026, seeded start points, a 50-query search test set, fault-injection tests and recorded live-feed snapshots; **evaluate** forecast error, the share of planned moves that actually helped, search false-confidence and capacity feasibility; **and investigate failures involving** demand shocks, weekends, hub stations, far-from-surplus riders, uneven coverage and stale live data.

### What changed since A2

A2 planned from a replay of September trips, so every station's need was a forecast. A3 adds Citi Bike's **live station feed (GBFS)**: the system now knows how many bikes and free docks each station actually has, and recommends moves only against that real stock. The evaluation then asked where the system works, where it fails and what to restrict.

### Submission package

| Item | Contents | Where |
|---|---|---|
| **A. Dossier snapshot** | Curated evidence from the project dossier | Appendix A (`A_dossier_snapshot.md`) |
| **B. Evaluation artifact** | Test sets, harness, results, rubric and summary table | Section 3; code in `backend/evaluation/`; test sets in `docs/a3/eval/`; results in `docs/a3/results/`; regenerate with `python -m evaluation.run_eval` |
| **C. Risk + boundary artifact** | Risk register; oversight, refusal, approval and logging decisions | Sections 2 and 5 |
| **D. Red-team log** | Cross-team findings (to complete) and the internal adversarial suite | Section 6 |
| **E. Draft system card** | Intended use, out-of-scope use, sources, limitations, evidence, risks, guidance | Section 7 |
| **F. Team contribution snapshot** | One line per member | Appendix F |

| Review section | Where |
|---|---|
| 1 Updated system + semantic map | Section 1 |
| 2 Risk register | Section 2 |
| 3 Evaluation plan + test set | Section 3 |
| 4 Failure analysis | Section 4 |
| 5 Oversight + system boundaries | Section 5 |
| 6 Red-team evidence | Section 6 |
| 7 System-card progress | Section 7 |
| 8 Readiness decisions | Section 8 |
