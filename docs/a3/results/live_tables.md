**E2b. Flow-only need vs inventory-aware need on the latest live snapshot** (2026-12-02T14:24 New York time, 108 stations, 3 h window)

| Measure | Flow-only (A2 logic) | Inventory-aware (A3) |
|---|---|---|
| Stations called surplus / overflow | 52 | 6 |
| Stations called deficit / running empty | 25 | 29 |
| Surplus stations where the request exceeds the bikes actually present | 16 | 0 (by construction) |
| Mean absolute difference in need (bikes) | 3.12 | |

**E4. Live stock prediction vs persistence** (status: **preliminary**; 40 snapshots over 78 min, 2026-12-02T13:06 to 2026-12-02T14:24 New York time; median feed age 86.0 s)

| Horizon | Station predictions | MAE: forecast + inventory | MAE: persistence | Skill vs persistence | Direction agreement | Corr. (observed change vs forecast flow) |
|---|---|---|---|---|---|---|
| 30 min | 2808 (26 snapshot pairs) | 0.742 | 0.691 | -0.074 | 100% (n=23) | 0.105 |
| 60 min | 1188 (11 snapshot pairs) | 1.108 | 1.08 | -0.026 | 83% (n=41) | 0.159 |

| Horizon | Alert | Forecast + inventory: precision / recall (TP, FP, FN) | Persistence: precision / recall (TP, FP, FN) |
|---|---|---|---|
| 30 min | will be empty | 0.809 / 0.931 (1005, 237, 75) | 0.879 / 0.895 (967, 133, 113) |
| 30 min | will be full | 0.715 / 0.896 (198, 79, 23) | 0.738 / 0.905 (200, 71, 21) |
| 60 min | will be empty | 0.786 / 0.93 (401, 109, 30) | 0.848 / 0.893 (385, 69, 46) |
| 60 min | will be full | 0.593 / 0.853 (64, 44, 11) | 0.547 / 0.853 (64, 53, 11) |
