**E2b. Flow-only need vs inventory-aware need on the latest live snapshot** (2026-12-02T13:28 New York time, 108 stations, 3 h window)

| Measure | Flow-only (A2 logic) | Inventory-aware (A3) |
|---|---|---|
| Stations called surplus / overflow | 43 | 7 |
| Stations called deficit / running empty | 30 | 40 |
| Surplus stations where the request exceeds the bikes actually present | 15 | 0 (by construction) |
| Mean absolute difference in need (bikes) | 2.38 | |

**E4. Live stock prediction vs persistence** (status: **preliminary**; 12 snapshots over 22 min, 2026-12-02T13:06 to 2026-12-02T13:28 New York time; median feed age 84.0 s)

Not enough recorded history yet for any horizon. Re-run the logger and `run_eval` (see Section 8).
