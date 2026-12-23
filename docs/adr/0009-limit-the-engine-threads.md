# 0009. Limit the engine's threads

Status: accepted, 2026-12-23

## Context

DBOS runs its database calls on a thread pool without an upper limit. With 40 open runs, two workers held 127 threads. With 200 runs the machine refused new threads ("can't start new thread"), workflows failed at random steps, and only 44 of 200 runs completed in a scenario without any injected fault.

## Options

- Raise the limit for this user. That needs root, and every other machine would hit the same wall at its own number.
- Take fewer runs per worker. Runs mostly wait for people, so workers would sit idle while runs queue.
- Set `max_executor_threads`.

## Decision

`engine.threads` limits the pool to 8 per worker, the size of the connection pool. A run that waits for a decision is a coroutine and needs no thread.

## Consequences

- The same 200 runs complete in 9 seconds with 16 threads per worker, counting the engine's own.
- A test holds eight waiting runs on two threads and then finishes all of them.
- Synchronous steps would occupy the pool. All steps here are asynchronous.
