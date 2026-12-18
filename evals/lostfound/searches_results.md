# Search results

18 December 2026, synthetic data.

300 items, 120 queries with a right item and 30 without.

| Search | Right item first | In the top 5 | In the top 10 | MRR | Finds nothing when there is nothing |
|---|---|---|---|---|---|
| Keywords only | 47/120 (39%) | 55/120 (46%) | 55/120 (46%) | 0.42 | 30/30 |
| Meaning only | 72/120 (60%) | 111/120 (92%) | 114/120 (95%) | 0.73 | 19/30 |
| Both (the app) | 79/120 (66%) | 111/120 (92%) | 114/120 (95%) | 0.77 | 19/30 |
| Both, with network and day | 96/120 (80%) | 115/120 (96%) | 116/120 (97%) | 0.87 | n/a |

| Visitors at once | Network and day | Half are under | 95% are under | Slowest |
|---|---|---|---|---|
| 1 | no | 14 ms | 18 ms | 113 ms |
| 20 | no | 212 ms | 293 ms | 413 ms |
| 1 | yes | 16 ms | 21 ms | 78 ms |
| 20 | yes | 203 ms | 294 ms | 418 ms |
