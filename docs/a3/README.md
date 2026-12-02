# A3 package index

Build the PDF: `node docs/a3/build/build_report.js` (needs `puppeteer-core`, `marked`, Chrome; set `A3_TOOLS` to the folder with `node_modules`).
Regenerate evidence: `cd backend && uv run python -m evaluation.run_eval && uv run python -m evaluation.make_tables`.
Record live data: `cd backend && uv run python -m evaluation.gbfs_logger --minutes 300 --every 120`.

| Package item | File(s) |
|---|---|
| A Dossier snapshot | `A_dossier_snapshot.md` |
| B Evaluation artifact | `03_evaluation_plan_and_results.md`, `backend/evaluation/`, `eval/`, `results/` |
| C Risk + boundary artifact | `02_risk_register.md`, `05_oversight_and_boundaries.md` |
| D Red-team log | `06_red_team_log.md` (**section 6A must be completed from the other team's notes**) |
| E Draft system card | `07_system_card.md` |
| F Team contributions | `F_team_contributions.md` (**fill in**) |
| Combined PDF | `CSCI4150_A3_Citi_Bike_Rebalancer.pdf` |
