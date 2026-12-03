# Live feed audit

As of Wed 9:32 pm (2026-12-02T21:32:24-05:00). Feed 69 s old. 109 JC/HB stations; history: 2026-10 (JC-202610-citibike-tripdata.zip).

| Check | Stations | Meaning |
|---|---|---|
| STALE | 1 | station has not reported recently (blocked) |
| NOT_RENTING | 1 | not renting bikes (pickups blocked) |
| NOT_RETURNING | 1 | not accepting returns (drop-offs blocked) |
| NOT_INSTALLED | 1 | not installed (blocked) |
| NO_CAPACITY | 1 | no capacity listed (blocked) |
| UNACCOUNTED_DOCKS | 0 | docks not explained by bikes, free docks or out of service (warning) |
| OVERFLOW | 0 | more bikes than docks (warning) |
| GLITCH | 0 | impossible or jumping values (blocked, last good kept) |
| NO_HISTORY | 1 | new station without trip history (warning) |
| MISSING_LIVE | 0 | in trip history but missing from the feed (blocked) |

## Stations with checks

| Station | Check | Message |
|---|---|---|
| JC141 Port Liberte Ferry Terminal | STALE (block) | This station last reported 29936312 min ago (limit 10 min). |
| JC141 Port Liberte Ferry Terminal | NOT_INSTALLED (block) | The station is not installed. |
| JC141 Port Liberte Ferry Terminal | NOT_RENTING (block) | The station is not renting bikes right now. |
| JC141 Port Liberte Ferry Terminal | NOT_RETURNING (block) | The station is not accepting returns right now. |
| JC141 Port Liberte Ferry Terminal | NO_CAPACITY (block) | The station has no capacity listed. |
| JC141 Port Liberte Ferry Terminal | NO_HISTORY (warn) | New station with no trip history; its forecast uses nearby stations. |
