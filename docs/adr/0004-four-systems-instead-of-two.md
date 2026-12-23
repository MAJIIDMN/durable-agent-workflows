# 0004. Compare four systems, not two

Status: accepted, 2026-12-23

## Context

A plain loop against a durable workflow mixes three separate improvements: starting lost runs again, idempotency keys, and stored steps. A reader could fairly say that keys alone would fix the duplicates.

## Decision

Add one improvement at a time:

1. Plain loop. A killed worker loses its runs.
2. Plain loop whose lost and failed runs are submitted again.
3. The same with an idempotency key per record.
4. The durable workflow.

All four share the steps, the retry policy, the vendors, the faults and the reviewers.

## Consequences

- The table shows what the engine adds beyond good habits.
- The plain loop is not a straw man. It retries with the same backoff as the workflow.
