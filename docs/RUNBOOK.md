# Runbook

What to do when a durable run needs a person. The commands use the demo's settings. For other settings add `-c PATH`. The outputs shown come from one real run of the demo, with long lines cut. `cancel` is shown on the run that failed above, after its retry.

Start the demo in one terminal with `make demo` and use another one for the commands. `list` shows the status of each run, `show` the stored steps of one.

```bash
uv run durable-agent list
uv run durable-agent show onboard-acme-tools
```

| Status | Meaning | Section |
|---|---|---|
| `ENQUEUED` | No worker has taken the run | [A run does not move](#a-run-does-not-move) |
| `PENDING` | A worker holds it. It works, waits for a person, or its worker is dead | [A run does not move](#a-run-does-not-move) |
| `ERROR` | A step used up its attempts, or failed for good | [A step keeps failing](#a-step-keeps-failing) |
| `CANCELLED` | Someone cancelled it | [Continue a run](#continue-a-run) |
| `SUCCESS` | Finished. The outcome is next to it | None |

## A run does not move

Look at the last stored step.

```text
$ durable-agent show onboard-acme-tools
onboard-acme-tools: PENDING
  ...
  7 06:53:36 assess                     Acme Tools GmbH matches its documents. No sanctions match found.
  8 06:54:12 ask for approval
 10 06:54:12 DBOS.sleep                 1798010652.4049413
```

`ask for approval` without a `DBOS.recv` after it means that the run waits for a person. `DBOS.sleep` holds the deadline in seconds since 1970, and `date -d @1798010652` makes it readable. Decide on the page or with a command:

```bash
uv run durable-agent decide onboard-acme-tools --approve --reviewer sam
```

If any other step is last and nothing changes for longer than all retries take, the worker is probably dead. Its runs belong to its name, and they continue when a worker with the same name starts:

```bash
uv run durable-agent worker --name worker-0
```

Never run two workers under one name at the same time. Both would work on the same runs.

This is the run above after its worker was killed with `kill -9`. The decision was sent while no worker was running:

```text
  8 06:54:12 ask for approval
  9 06:56:14 DBOS.recv                  {'approved': True, 'reviewer': 'sam'}
 10 06:54:12 DBOS.sleep                 1798010652.4049413
 11 06:56:31 create crm                 {'id': 'crm-1'}
 12 06:56:51 create erp                 {'id': 'erp-1'}
```

Steps 1 to 8 kept their old times. The new worker read them from the database.

## A step keeps failing

Transient errors are tried again with growing pauses. A run ends in `ERROR` when the attempts are used up, or at once when a retry cannot help.

```text
$ durable-agent list
onboard-no-papers              ERROR      no documents in samples/no-papers

$ durable-agent show onboard-no-papers
onboard-no-papers: ERROR no documents in samples/no-papers
  1 06:53:31 gather                     error: no documents in samples/no-papers
```

Fix the cause first, here by adding the documents. Then continue the run at the failed step:

```text
$ durable-agent retry onboard-no-papers
continues at step 1
```

Without the fix the run fails at the same step again. That costs nothing but the attempts, because the steps before it are not repeated.

## Continue a run

`retry` works for `ERROR` and `CANCELLED`. Stored results are kept, so the model is not paid again and nobody is asked twice.

- After an error, the run repeats the failed step and goes on from there.
- After a cancel, it goes on after the last stored step.

If the code of the workflow has changed since the run started, the stored steps must still match it. [ADR 0008](adr/0008-patch-running-workflows.md) shows how release 2 keeps them compatible.

To stop a run before its next step:

```text
$ durable-agent cancel onboard-no-papers
cancelled
```

Records it had already created stay. The next section removes them.

## Undo records by hand

The workflow undoes its own records when a service refuses the vendor. A person has to do it in two cases: an undo step failed for good, or a run was cancelled between the CRM and the ERP record.

```bash
uv run durable-agent void onboard-acme-tools
```

It undoes the ERP record first and then the CRM record, and prints a line for each. If a service does not answer, the command stops with an error. Run it again later.

`void` uses the keys of the run, so it also works when the id of the record is unknown. It is safe to repeat. A create that arrives late under a voided key is refused.
