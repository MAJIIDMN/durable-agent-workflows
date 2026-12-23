# Failure injection results

200 runs per row on 2 workers, seed 7. 2026-12-23, Python 3.12.3, DBOS 3.9.0, 2 CPUs, 836 MB of memory, load average 11.6.

Runs start over 8 s. Reviewers answer after 1 to 4 s.

A row starts over when the machine froze for more than 1 s. That happened 14 times. Longest freeze in a row that counts: 0.8 s.

## Nothing fails

| System | Completed | Duplicate records | Orphan records | Asked again | Wasted tokens | Recovery p50 / max | Run time p50 / p95 |
|---|---|---|---|---|---|---|---|
| Plain loop | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 2.8 s / 4.2 s |
| + resubmit lost runs | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 3.1 s / 5.3 s |
| + idempotency keys | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 2.6 s / 4.1 s |
| Durable workflow | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 16.1 s / 17.5 s |

## Workers killed

| System | Completed | Duplicate records | Orphan records | Asked again | Wasted tokens | Recovery p50 / max | Run time p50 / p95 |
|---|---|---|---|---|---|---|---|
| Plain loop | 93/200 (46.5%) | 0 | 1 | 0 | 48,624 (48.2%) | 99 of 99 never resumed | 3.0 s / 5.0 s |
| + resubmit lost runs | 199/200 (99.5%) | 1 | 0 | 92 | 55,590 (33.2%) | 2.3 s / 4.3 s | 5.2 s / 8.4 s |
| + idempotency keys | 200/200 (100.0%) | 0 | 0 | 108 | 61,980 (35.5%) | 1.3 s / 2.6 s | 3.7 s / 6.7 s |
| Durable workflow | not measured, the machine froze | | | | | | |

## Code size

| Part | Lines of code |
|---|---|
| Plain agent | 68 |
| Durable agent | 94 |
| SQLite setup for the engine | 71 |
| Start, inspect, decide and retry from outside | 119 |
