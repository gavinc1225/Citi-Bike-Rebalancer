# Station state engine, live evaluation

Generated 2026-12-02T21:41:56 from `JC-202610-citibike-tripdata.zip`.

## EQ11, forecast test on 2026-10
Trained on 29 days, last 2 days held out. MAE of 3-hour net flow (arrivals - departures) per station; lower is better.

| Day / window | Pace | History | Last 2 days | History x pace |
|---|---|---|---|---|
| 2026-10-30 weekday 09-12 | 0.86 | 1.912 | 2.333 | 1.822 |
| 2026-10-30 weekday 12-15 | 0.95 | 2.02 | 2.144 | 2.019 |
| 2026-10-30 weekday 15-18 | 1.09 | 3.196 | 3.565 | 3.41 |
| 2026-10-30 weekday 18-21 | 1.1 | 3.379 | 4.111 | 3.584 |
| 2026-10-31 offday 09-12 | 0.98 | 2.22 | 2.63 | 2.223 |
| 2026-10-31 offday 12-15 | 1.08 | 2.491 | 2.829 | 2.524 |
| 2026-10-31 offday 15-18 | 1.19 | 3.041 | 3.144 | 3.097 |
| 2026-10-31 offday 18-21 | 1.27 | 2.605 | 2.931 | 2.838 |

Reported per day type and window; two held-out days is a small sample, so read differences of a few hundredths as ties.

## EQ9, empty/full alerts
Not enough data yet: 1 calendar day(s) of snapshots recorded (8.5 h); needs at least 5 with the last 2 held out. Run `python -m app.collector` and re-run this script.

## EQ10, whole-day impact of the morning plan
Not enough data yet: 1 calendar day(s) of snapshots recorded (8.5 h); needs at least 5 with the last 2 held out. Run `python -m app.collector` and re-run this script.

## Feed audit summary
4429 station-snapshots across 41 feed updates, 8.5 h, 1 calendar day(s).

| Check | Share of station-snapshots |
|---|---|
| NOT_INSTALLED | 0.0% |
| NOT_RENTING | 0.0% |
| NOT_RETURNING | 0.0% |
| NO_CAPACITY | 0.0% |
| NO_HISTORY | 0.0% |
| STALE | 0.0% |

| Day | Operator moves seen (>= 5 bikes) |
|---|---|
| 2026-12-02 | 2 |
