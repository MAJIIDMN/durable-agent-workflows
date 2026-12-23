# 0002. Make SQLite writers queue on a lock file

Status: accepted, 2026-12-23

## Context

SQLite allows one writer at a time. The others sleep up to 100 ms and look again, in no order. In early runs a replaced worker waited up to 20 seconds for its first write while the other worker kept writing. The machine was also short of memory at the time, so the lock was not the only cause.

Two processes with eight writing threads each, five seconds per run:

| Waiting | Writes per second | Longest wait |
|---|---|---|
| SQLite's own, run 1 | 457 | 6,039 ms |
| Lock file, run 1 | 447 | 666 ms |
| SQLite's own, run 2 | 426 | 6,335 ms |
| Lock file, run 2 | 434 | 885 ms |

## Decision

Each connection takes `flock` on `<database>.lock` before a write transaction and releases it after the commit. DBOS accepts a custom SQLAlchemy engine, so this needs no patch.

## Consequences

- The longest wait drops from about 6 seconds to under 1, at the same write rate.
- The typical 99th percentile gets worse, because every writer now waits a little instead of a few waiting very long.
- The kernel releases the lock when a process is killed.
- `flock` exists on Linux and macOS only.
- On Postgres this file is not needed.
