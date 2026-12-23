# 0008. Change the workflow with a patch marker

Status: accepted, 2026-12-23

## Context

Runs wait for people, so a deploy always meets runs that started on older code. A new step in the middle would no longer match their stored history.

## Options

- Keep old workers until their runs end. With day-long approvals that means two versions for days.
- `DBOS.patch`. New runs take the new path, and runs that already passed the point keep the old one.

## Decision

Release 2 adds the bank account check behind `DBOS.patch_async("check-bank")`. The application version is fixed, so new workers recover old runs. The setting `release` stands in for two versions of the code.

## Consequences

- One worker version runs at a time.
- The marker stays in the code until no old run is open.
- A run that was past the point never gets the bank check. If a check must cover old runs too, it needs its own workflow.
