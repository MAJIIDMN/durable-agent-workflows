# 0005. Let the mock services count, not the agents

Status: accepted, 2026-12-23

## Context

A system that reports its own success can be wrong in the cases that matter, for example when it thinks a create failed that did succeed.

## Decision

The mock model, CRM, ERP and review desk run in the experiment's process and keep their own records. A run is complete only if its outcome is the one the seed prescribes and the CRM and ERP hold exactly the records that belong to that outcome.

Tokens are wasted when a prompt was billed more than once, or when it belongs to a run that did not complete. The fake model bills answers that nobody waited for, as real providers do when a client gives up.

The experiment also measures how long its own process was kept from running. If that exceeds one second, the attempt is thrown away on the spot, before its result is known, and the row starts over. The report counts these attempts. After ten of them the row is reported as not measured. On a machine that swaps, calls time out that no scenario asked for.

## Consequences

- Killed workers cannot distort the numbers.
- "Completed" is stricter than "the workflow returned". A vendor with two CRM records does not count.
