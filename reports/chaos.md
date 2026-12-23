# Failure injection results

200 runs per row on 2 workers, seed 7. 2026-12-23, Python 3.12.3, DBOS 3.9.0, 8 CPUs, 15621 MB of memory, load average 1.7.

Runs start over 8 s. Reviewers answer after 1 to 4 s.

A row starts over when the machine froze for more than 1 s. That happened 0 times. Longest freeze in a row that counts: 0.1 s.

## Nothing fails

| System | Completed | Duplicate records | Orphan records | Asked again | Wasted tokens | Recovery p50 / max | Run time p50 / p95 |
|---|---|---|---|---|---|---|---|
| Plain loop | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 2.5 s / 3.9 s |
| + resubmit lost runs | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 2.5 s / 3.9 s |
| + idempotency keys | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 2.5 s / 3.8 s |
| Durable workflow | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 24.3 s / 26.6 s |

## Workers killed

| System | Completed | Duplicate records | Orphan records | Asked again | Wasted tokens | Recovery p50 / max | Run time p50 / p95 |
|---|---|---|---|---|---|---|---|
| Plain loop | 76/200 (38.0%) | 0 | 6 | 0 | 55,310 (56.4%) | 121 of 121 never resumed | 4.0 s / 5.8 s |
| + resubmit lost runs | 200/200 (100.0%) | 0 | 0 | 92 | 53,144 (32.1%) | 1.1 s / 1.1 s | 3.1 s / 5.7 s |
| + idempotency keys | 200/200 (100.0%) | 0 | 0 | 88 | 50,672 (31.0%) | 1.0 s / 1.1 s | 3.0 s / 5.3 s |
| Durable workflow | 200/200 (100.0%) | 0 | 0 | 0 | 1,169 (1.0%) | 1.0 s / 1.5 s | 4.6 s / 7.1 s |

## Model errors and an outage

| System | Completed | Duplicate records | Orphan records | Asked again | Wasted tokens | Recovery p50 / max | Run time p50 / p95 |
|---|---|---|---|---|---|---|---|
| Plain loop | 105/200 (52.5%) | 0 | 0 | 0 | 5,233 (8.1%) | n/a | 3.5 s / 6.9 s |
| + resubmit lost runs | 200/200 (100.0%) | 0 | 0 | 0 | 7,570 (6.3%) | n/a | 6.0 s / 11.0 s |
| + idempotency keys | 200/200 (100.0%) | 0 | 0 | 0 | 7,570 (6.3%) | n/a | 6.0 s / 11.0 s |
| Durable workflow | 200/200 (100.0%) | 0 | 0 | 0 | 3,738 (3.2%) | n/a | 8.8 s / 12.9 s |

## CRM and ERP faults

| System | Completed | Duplicate records | Orphan records | Asked again | Wasted tokens | Recovery p50 / max | Run time p50 / p95 |
|---|---|---|---|---|---|---|---|
| Plain loop | 177/200 (88.5%) | 24 | 0 | 0 | 12,976 (11.5%) | n/a | 2.9 s / 5.7 s |
| + resubmit lost runs | 177/200 (88.5%) | 24 | 0 | 0 | 12,976 (11.5%) | n/a | 3.0 s / 5.6 s |
| + idempotency keys | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 3.0 s / 5.7 s |
| Durable workflow | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 3.6 s / 6.5 s |

## Deploy of a new release

| System | Completed | Duplicate records | Orphan records | Asked again | Wasted tokens | Recovery p50 / max | Run time p50 / p95 |
|---|---|---|---|---|---|---|---|
| Plain loop | 139/200 (69.5%) | 0 | 1 | 0 | 33,555 (30.1%) | 60 of 60 never resumed | 2.3 s / 4.0 s |
| + resubmit lost runs | 199/200 (99.5%) | 1 | 0 | 58 | 29,774 (20.4%) | 1.0 s / 1.1 s | 2.9 s / 5.0 s |
| + idempotency keys | 199/200 (99.5%) | 0 | 1 | 58 | 29,774 (20.4%) | 1.0 s / 1.1 s | 2.9 s / 4.9 s |
| Durable workflow | 200/200 (100.0%) | 0 | 0 | 1 | 0 (0.0%) | 1.2 s / 1.4 s | 4.2 s / 6.3 s |

## Late and absent reviewers

| System | Completed | Duplicate records | Orphan records | Asked again | Wasted tokens | Recovery p50 / max | Run time p50 / p95 |
|---|---|---|---|---|---|---|---|
| Plain loop | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 3.0 s / 20.1 s |
| + resubmit lost runs | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 3.0 s / 20.1 s |
| + idempotency keys | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 3.0 s / 20.1 s |
| Durable workflow | 200/200 (100.0%) | 0 | 0 | 0 | 0 (0.0%) | n/a | 3.8 s / 20.5 s |

## Code size

| Part | Lines of code |
|---|---|
| Plain agent | 68 |
| Durable agent | 94 |
| SQLite setup for the engine | 71 |
| Start, inspect, decide and retry from outside | 122 |
