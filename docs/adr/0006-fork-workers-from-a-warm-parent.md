# 0006. Fork workers from a warm parent

Status: accepted, 2026-12-23

## Context

Importing the engine took 4 to 25 seconds on the test machine, depending on how much memory other programs used. That time would dominate every recovery measurement and has nothing to do with the engine.

## Decision

Python's fork server imports everything once. Workers are forked from it, and `gc.freeze` keeps most of that memory shared.

## Consequences

- Recovery times cover detection, the restart delay from the config, opening the database and picking up runs. They leave out the interpreter's start. Add your own process start time to them.
- A worker is still a separate process, and `SIGKILL` ends it like any other.
