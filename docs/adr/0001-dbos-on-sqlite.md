# 0001. Run the durable agent on DBOS with a SQLite file

Status: accepted, 2026-12-23

## Context

The agent needs stored steps, durable timers, signals and recovery. The machine has 836 MB of memory, no Docker and no database server that this project may use.

## Options

- Temporal or Restate. Both need a server process.
- DBOS Transact. A Python library that stores workflow state in Postgres or SQLite.
- A small engine written for this repository. Full control, but the comparison would then measure my engine instead of one that people use.

## Decision

DBOS 3.9 with a SQLite system database. Its documentation supports SQLite and recommends Postgres for production.

## Consequences

- Nothing to install or start besides the package.
- All workers must run on one machine, because they share a file.
- DBOS recovers a worker's runs when a worker with the same `executor_id` starts. Without its paid control plane, something else has to restart workers. Here the fleet does it, in production a process manager would.
- A waiting run stays in a worker's memory. Moving it out (`suspend=True`) belongs to the paid extensions.
