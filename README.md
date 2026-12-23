# Durable agent workflows

One vendor onboarding agent, built as a plain loop and as a durable workflow, compared under injected failures.

[![ci](https://github.com/MAJIIDMN/durable-agent-workflows/actions/workflows/ci.yml/badge.svg)](https://github.com/MAJIIDMN/durable-agent-workflows/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.12%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)

[Quick start](#quick-start) · [Results](#results) · [How it works](#how-it-works) · [Usage](#usage) · [Limitations](#limitations) · [Design](docs/DESIGN.md) · [Runbook](docs/RUNBOOK.md)

Kill workers three times while 200 runs are under way, and the plain loop finishes 76 of them. The workflow stores every step, so a new worker continues where the old one died, and all 200 finish.

## Why

An agent that waits a day for an approval will meet a crash or a deploy during that day. A plain loop then forgets what it did. Started again, it pays the model a second time, asks the reviewer a second time and may create a second record.

Durable execution engines promise to fix this. This repository measures how much of the fix comes from the engine, and how much you also get from two cheaper habits: submitting lost runs again, and sending idempotency keys.

## Quick start

You need Linux, Python 3.12 or newer, [uv](https://docs.astral.sh/uv/) and `make`.

```bash
git clone https://github.com/MAJIIDMN/durable-agent-workflows.git
cd durable-agent-workflows
make setup
make demo
```

Then, in a second terminal:

```bash
uv run durable-agent start acme-tools
```

Open <http://127.0.0.1:18080>. The run waits there for your approval. Before you give it, kill the worker with the `kill -9` command that the demo printed. The demo starts another worker, and the run carries on with the steps it had stored.

Everything runs offline with a fake model. `make smoke` runs a small version of the failure tests.

## Results

`make chaos` sends 200 vendors through each system on two workers and breaks something while they run. Every system meets the same vendors, faults and reviewers.

| What breaks | System | Completed | Duplicate records | Orphan records | Reviewer asked again | Wasted tokens | Recovery, median / longest | Run time, median / p95 |
|---|---|---|---|---|---|---|---|---|
| Nothing fails | Plain loop | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 2.5 s / 3.9 s |
|  | + resubmit lost runs | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 2.5 s / 3.9 s |
|  | + idempotency keys | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 2.5 s / 3.8 s |
|  | Durable workflow | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 24.3 s / 26.6 s |
| Workers killed | Plain loop | 76/200 | 0 | 6 | 0 | 55,310 (56%) | never | 4.0 s / 5.8 s |
|  | + resubmit lost runs | 200/200 | 0 | 0 | 92 | 53,144 (32%) | 1.1 s / 1.1 s | 3.1 s / 5.7 s |
|  | + idempotency keys | 200/200 | 0 | 0 | 88 | 50,672 (31%) | 1.0 s / 1.1 s | 3.0 s / 5.3 s |
|  | Durable workflow | 200/200 | 0 | 0 | 0 | 1,169 (1%) | 1.0 s / 1.5 s | 4.6 s / 7.1 s |
| Model errors and an outage | Plain loop | 105/200 | 0 | 0 | 0 | 5,233 (8%) | n/a | 3.5 s / 6.9 s |
|  | + resubmit lost runs | 200/200 | 0 | 0 | 0 | 7,570 (6%) | n/a | 6.0 s / 11.0 s |
|  | + idempotency keys | 200/200 | 0 | 0 | 0 | 7,570 (6%) | n/a | 6.0 s / 11.0 s |
|  | Durable workflow | 200/200 | 0 | 0 | 0 | 3,738 (3%) | n/a | 8.8 s / 12.9 s |
| CRM and ERP faults | Plain loop | 177/200 | 24 | 0 | 0 | 12,976 (12%) | n/a | 2.9 s / 5.7 s |
|  | + resubmit lost runs | 177/200 | 24 | 0 | 0 | 12,976 (12%) | n/a | 3.0 s / 5.6 s |
|  | + idempotency keys | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 3.0 s / 5.7 s |
|  | Durable workflow | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 3.6 s / 6.5 s |
| Deploy of a new release | Plain loop | 139/200 | 0 | 1 | 0 | 33,555 (30%) | never | 2.3 s / 4.0 s |
|  | + resubmit lost runs | 199/200 | 1 | 0 | 58 | 29,774 (20%) | 1.0 s / 1.1 s | 2.9 s / 5.0 s |
|  | + idempotency keys | 199/200 | 0 | 1 | 58 | 29,774 (20%) | 1.0 s / 1.1 s | 2.9 s / 4.9 s |
|  | Durable workflow | 200/200 | 0 | 0 | 1 | 0 (0%) | 1.2 s / 1.4 s | 4.2 s / 6.3 s |
| Late and absent reviewers | Plain loop | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 3.0 s / 20.1 s |
|  | + resubmit lost runs | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 3.0 s / 20.1 s |
|  | + idempotency keys | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 3.0 s / 20.1 s |
|  | Durable workflow | 200/200 | 0 | 0 | 0 | 0 (0%) | n/a | 3.8 s / 20.5 s |

A run is completed when its outcome is right and the CRM and ERP hold exactly the records that belong to it. An orphan is a record whose run did not end as onboarded. Tokens are wasted when a prompt is paid twice or its run is lost.

- **The plain loop loses every run its worker held.** Memory is all it has.
- **Submitting lost runs again brings them back.** That was enough to complete all 200 with killed workers, but a third of the tokens were wasted and reviewers got 92 requests a second time.
- **Idempotency keys stop the duplicates** when a service stores a record and its answer is lost. Those faults left 24 duplicates without keys, and none with them.
- **Keys alone did not survive the deploy.** Release 2 adds a field to the record. One run was submitted again and sent its old key with the new content, so the CRM refused it and the first record stayed behind as an orphan.
- **The durable workflow completed every run in all six scenarios.** With killed workers it wasted 1% of the tokens and asked nobody twice. Its recovery is no faster than that of the resubmitted loop.
- **It is slower in every scenario.** Its median run took 0.6 to 2.8 s longer than with idempotency keys, leaving out the first scenario. There the table shows 24.3 s, a delay that hit nearly all runs of that row. Twelve repeats of the row took 3.3 to 4.3 s against 2.5 s. The cause of the slow one is unknown, so expect such stalls.

With no faults, or with late reviewers only, all four systems complete every run and the plain loop is the fastest choice.

All rows come from one laptop with 8 CPUs. The [report](reports/chaos.md) has the environment and the code size of both agents.

## How it works

```mermaid
flowchart LR
  G[gather<br/>documents] --> X[extract fields<br/>model]
  X --> S[check<br/>sanctions list]
  S --> A[summary<br/>model]
  A --> H{person<br/>approves?}
  H -->|yes| C[create<br/>CRM record]
  H -->|no answer| E[escalate] --> H
  C --> P[create<br/>ERP record]
  P -->|refused| V[void both]
```

- **Same steps, two agents.** Both call the functions in [steps.py](src/onboarding/agents/steps.py) with the same retries. Only the control flow around them differs: [plain.py](src/onboarding/agents/plain.py) and [durable.py](src/onboarding/agents/durable.py).
- **The engine** is [DBOS](https://docs.dbos.dev/) on a SQLite file. It stores the result of each step, the deadline of each wait and each decision.
- **Records are created with a key** made from the run and the service. A repeated create returns the first record, and an undo works even when the answer to the create was lost.
- **The mock services keep the books.** The model, CRM, ERP and review desk count what reached them, so no agent reports on itself.

[docs/DESIGN.md](docs/DESIGN.md) has the crash recovery sequence, the failure modes and the decision records.

## Usage

### Run the failure tests

```bash
make chaos                                                          # everything, writes reports/
uv run durable-agent chaos --scenario deploy --system durable       # one row
uv run durable-agent chaos --scenario deploy -o runs=50 -o seed=1   # other settings
```

Scenarios and fault rates are in [configs/chaos.yaml](configs/chaos.yaml). A fault depends on the seed and the request, so every system meets the same ones.

### Inspect and repair runs

| Command | Effect |
|---|---|
| `durable-agent list` | The newest runs and their status |
| `durable-agent show RUN` | Every stored step with its result |
| `durable-agent decide RUN --approve` | Send the decision, as the page does |
| `durable-agent retry RUN` | Continue a failed run at the failed step |
| `durable-agent void RUN` | Undo its CRM and ERP records by hand |

The [runbook](docs/RUNBOOK.md) shows them on real problems.

### Use a real model

Any server with an OpenAI-compatible `/chat/completions` works. In a copy of [configs/demo.yaml](configs/demo.yaml), set `tools.llm.params` to its `base_url`, `model` and `key_env`, the name of the environment variable that holds the key. This path has a test against a mock server and has not been tried with a paid provider.

## Limitations

- **One machine.** Workers share a SQLite file. DBOS recommends Postgres for production.
- **A fake model.** It copies labelled fields from tidy documents. Extraction quality is not measured, and token counts are characters divided by four.
- **Short waits.** Reviewers answer after 1 to 4 s, where real ones take hours. The delay was first 0.2 to 0.8 s and was raised after the first results. Longer waits put more open runs at risk in each kill, which favours the durable workflow.
- **One seed, one run per row.** Timings vary between runs, and other programs were open on the laptop.
- **A step can run twice.** A crash between a call and its stored result repeats the call. Records are safe because of their keys, but a model call in flight is paid again.
- **Screening trusts the documents.** It checks the registered name only. A bank letter in another name is not noticed.
- **No login.** The page listens on localhost and is open to every account on the machine. The database holds bank details without encryption.

## Roadmap

- [x] Plain and durable agent, approvals with escalation, compensation
- [x] Failure injection: kills, model errors, service faults, deploys, late reviewers
- [x] Release 2 of the workflow while release 1 runs are open
- [x] Page, commands and runbook
- [ ] Postgres, with workers on several machines
- [ ] Temporal or Restate side by side
- [ ] OpenTelemetry traces
- [ ] Object storage for large documents
- [ ] The workflow as an MCP tool or A2A agent

## Development

```bash
make lint test    # ruff and pytest, offline
```

| Folder | Content |
|---|---|
| `src/onboarding/` | The package: `agents`, `tools`, `services`, `fleet`, `chaos`, `ui` |
| `configs/` | Settings for the demo, the experiment and its small version |
| `reports/` | Committed results of `make chaos` |
| `docs/` | Design, runbook, decision records |

## License

[MIT](LICENSE). The vendors and the sanctions list are invented, see [data/README.md](data/README.md).
