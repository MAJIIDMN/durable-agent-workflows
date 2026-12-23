# Durable agent workflows

One vendor onboarding agent, built as a plain loop and as a durable workflow, compared under injected failures.

[![ci](https://github.com/MAJIIDMN/durable-agent-workflows/actions/workflows/ci.yml/badge.svg)](https://github.com/MAJIIDMN/durable-agent-workflows/actions/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.12%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)

[Quick start](#quick-start) · [Results](#results) · [How it works](#how-it-works) · [Usage](#usage) · [Limitations](#limitations) · [Design](docs/DESIGN.md) · [Runbook](docs/RUNBOOK.md)

Kill the workers three times while 200 runs are open, and the plain loop finishes 93 of them. The workflow stores every step, so a new worker continues where the old one died.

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

`make chaos` sends 200 vendors through each system on two workers and breaks something while they run. Here a worker is killed with `SIGKILL` after 2, 4 and 6 seconds:

| System | Completed | Duplicate records | Reviewer asked again | Wasted tokens | Recovery, median / longest |
|---|---|---|---|---|---|
| Plain loop | 93/200 | 0 | 0 | 48,624 (48%) | never |
| + resubmit lost runs | 199/200 | 1 | 92 | 55,590 (33%) | 2.3 s / 4.3 s |
| + idempotency keys | 200/200 | 0 | 108 | 61,980 (35%) | 1.3 s / 2.6 s |

A run is completed when its outcome is right and the CRM and ERP hold exactly the records that belong to it. Tokens are wasted when a prompt is paid twice or its run is lost.

- **The plain loop loses every run its worker held.** Memory is all it has.
- **Submitting lost runs again brings them back**, at the price of paying the model and asking the reviewer a second time. One vendor ended up with two CRM or ERP records.
- **Idempotency keys removed that duplicate.** The repeated work stays.

Without faults, all four systems complete 200 of 200 runs without waste. The durable one is slower: its median run took 16.1 s against 2.8 s for the plain loop, on a machine that was swapping.

**Not measured yet:** the durable workflow in this scenario, and the scenarios for model errors, service faults, deploys and late reviewers. The machine kept freezing, and the experiment refuses to score a row during which that happens. `make chaos` keeps the finished rows and continues with the missing ones. The [report](reports/chaos.md) has the measured rows in full.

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
- **Short waits.** Reviewers answer within seconds, where real ones take hours. Longer waits put more open runs at risk in each crash.
- **One seed, one run per row.** Timings come from a small shared machine and vary between runs.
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
