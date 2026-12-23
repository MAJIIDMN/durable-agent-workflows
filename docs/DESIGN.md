# Design

## Problem

An agent that onboards vendors reads documents, calls a model, waits for a person and then writes to two systems. It may run for a day. During that day its worker can crash, a deploy can replace it, the model can refuse calls, and a service can store a record without managing to say so.

This project builds the agent twice with the same steps and measures what stored progress changes.

## Goals

- Show on equal terms what a durable engine adds to a careful plain loop.
- Leave no duplicate and no half-finished vendor behind, whatever fails.
- Run offline on a small machine, with every fault seeded.

## Non-goals

- Several machines. SQLite ties all workers to one.
- A good extraction model. The fake model copies labelled fields.
- User accounts. The page listens on localhost and has no login.

## Architecture

```mermaid
flowchart LR
  subgraph outside [outside the agent, keeps its own books]
    LLM[fake model]
    CRM[CRM]
    ERP[ERP]
    DESK[review desk]
  end
  U[CLI or web page] -->|start, decide, retry| DB[(SQLite<br/>stored steps,<br/>timers, decisions)]
  DB <--> W1[worker 1]
  DB <--> W2[worker 2]
  W1 --> outside
  W2 --> outside
  F[fleet] -.->|starts and replaces| W1
  F -.-> W2
```

The plain agent has the same shape without the database. Runs and decisions reach its workers through a pipe and exist only in their memory.

| Module | Job |
|---|---|
| `core/` | Interfaces of the swappable tools, their registry, two error types |
| `tools/` | Documents, model, screening, CRM and ERP, review desk |
| `agents/` | The steps, the plain loop, the workflow, the database setup, the run store |
| `fleet/` | Worker processes: start, kill, replace |
| `services/` | Mock model, CRM, ERP and desk with seeded faults |
| `chaos/` | Scenarios, the experiment, its report |
| `ui/` | The reviewer's page |

## One run

```mermaid
flowchart TD
  G[gather documents] --> X[extract fields<br/>one model call per document]
  X --> S{on the<br/>sanctions list?}
  S -->|yes| B([blocked])
  S -->|no| K[check bank account<br/>release 2]
  K --> A[write a summary<br/>model call]
  A --> Q[ask for approval]
  Q --> D{decision<br/>in time?}
  D -->|no| E[escalate and wait again]
  E -->|still nothing| T([expired])
  D -->|rejected| R([rejected])
  E -->|approved| C[create CRM record]
  E -->|rejected| R
  D -->|approved| C
  C -->|ok| P[create ERP record]
  C -->|refused or no answer| V
  P -->|ok| O([onboarded])
  P -->|refused or no answer| V[void what was tried,<br/>newest first]
  V --> Z([compensated])
```

Everything between two boxes is stored by the durable agent before the next box starts.

## Recovery after a crash

```mermaid
sequenceDiagram
  participant W as worker-0
  participant DB as SQLite
  participant M as model
  participant N as new worker-0
  W->>M: extract
  M-->>W: fields
  W->>DB: store the step
  W->>DB: wait for a decision, store the deadline
  Note over W: SIGKILL
  Note over DB: a decision may arrive now and is kept
  N->>DB: which runs belong to worker-0?
  DB-->>N: run, with its stored steps
  N->>N: call the workflow from the top
  N->>DB: extract?
  DB-->>N: stored result, no model call
  N->>DB: decision?
  DB-->>N: approved
  N->>N: continue with the CRM record
```

A step that was running at the moment of the kill has no stored result, so it runs again. That is why every create carries an idempotency key. A model call in flight is paid for twice.

## Interfaces

All values that cross them are plain JSON. Methods raise `TransientError` when a retry may help and `PermanentError` when it cannot.

| Interface | Methods | Implementations |
|---|---|---|
| `DocumentSource` | `fetch(vendor_id)` | `folder`, `synthetic` |
| `LanguageModel` | `complete(instruction, text)` | `openai_compatible`, `in_process` |
| `Screener` | `check(name)` | `local_list` |
| `RecordService` | `create(payload, key)`, `void(key, record_id)` | `http` |
| `ReviewDesk` | `ask(run_id, kind, memo)` | `http`, `log` |

The names are chosen in YAML. [stages.py](../src/onboarding/core/stages.py) holds the contracts.

## Failure modes

| What fails | Plain loop | Durable workflow |
|---|---|---|
| Worker is killed | Its runs are gone. Submitted again, they start from zero | Resume after the last stored step |
| Killed between CRM and ERP record | The CRM record stays alone | ERP step runs, or both are voided |
| Decision arrives while no worker runs | Lost, the reviewer is asked again | Kept in the database |
| Model refuses for a short time | Retry with backoff | The same |
| Model is down longer than all retries | Run fails and starts from zero | Run fails, then continues at the failed step |
| Service stores a record, answer is lost | Second record, unless it sends a key | The key finds the first record |
| Service refuses for good | Undo by record id | Undo by key |
| Undo fails for good | Run fails, records stay | Run fails, see the [runbook](RUNBOOK.md) |
| Nobody decides | Escalate, then expire. A restart sets the timer back | Same, and the deadline survives a restart |
| Workflow code changes under open runs | All lost with the deploy | Patch marker keeps old runs on their path |
| Power cut | Everything in memory is gone | `synchronous: full` keeps every commit, `normal` may lose the last ones |

## Trust boundaries

- **Documents and model output are untrusted.** Extraction keeps four known fields, cuts them to 200 characters, and no text from them selects a step. A person approves every vendor that reaches a record.
- **A document can lie about the name.** Screening checks the name in the document. It cannot know the real one.
- **The page has no login.** It listens on 127.0.0.1, refuses other host names, and takes decisions only from its own origin. Anyone with an account on the machine can use it.
- **The database is trusted.** Whoever can write to it can approve vendors. History is JSON, so it cannot run code.
- **Vendor ids** become folder names, keys and run ids, so only letters, digits and dashes are accepted.

## Decisions

| ADR | Decision |
|---|---|
| [0001](adr/0001-dbos-on-sqlite.md) | Run on DBOS with a SQLite file |
| [0002](adr/0002-queue-writers-on-a-lock-file.md) | Make SQLite writers queue on a lock file |
| [0003](adr/0003-json-instead-of-pickle.md) | Store history as JSON |
| [0004](adr/0004-four-systems-instead-of-two.md) | Compare four systems, not two |
| [0005](adr/0005-the-world-keeps-the-books.md) | Let the mock services count |
| [0006](adr/0006-fork-workers-from-a-warm-parent.md) | Fork workers from a warm parent |
| [0007](adr/0007-void-by-key.md) | Undo records by idempotency key |
| [0008](adr/0008-patch-running-workflows.md) | Change the workflow with a patch marker |
| [0009](adr/0009-limit-the-engine-threads.md) | Limit the engine's threads |

## Testing

- **Agents** run every path (approved, rejected, blocked, late, expired, refused, lost reply) against in-memory services. The durable one uses the real engine and a real file, and is stopped and started again in the middle of a run.
- **Mock services** have their own tests, because the results depend on them.
- **The experiment's arithmetic** is checked on a worked example with known answers.
- **Real processes** are killed in one small experiment, in the tests and again in `make smoke`.
- **The page** is tested for foreign origins, foreign host names and markup in model output.

## What changes at scale

- **Postgres instead of SQLite.** Workers can then run on many machines, waits use notifications instead of polling, and the lock file goes away.
- **Something must restart workers** and hand over the runs of a machine that never returns (`DBOS.recover_workflows`).
- **Waiting runs take memory.** One worker holds each waiting run as a coroutine. Tens of thousands need suspension or a separate waiting table.
- **Large documents** belong in object storage, with only a reference in the history.
- **Old runs need deleting.** Nothing here removes them, and they contain bank details.
- **Traces.** DBOS can emit OpenTelemetry spans. They are not switched on.
