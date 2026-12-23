"""Start, inspect and steer durable runs from outside the workers."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from dbos import DBOSClient, DBOSPortableJSONSerializer

from onboarding.agents.database import open_database
from onboarding.agents.durable import APP, DECISION, QUEUE, WORKFLOW
from onboarding.config import Engine
from onboarding.core.errors import PermanentError
from onboarding.core.stages import Json
from onboarding.tools.documents import check_vendor_id

FINISHED = ("SUCCESS", "ERROR", "CANCELLED", "MAX_RECOVERY_ATTEMPTS_EXCEEDED")
_ASKS = {"ask for approval": "approval", "escalate": "escalation"}


@dataclass(frozen=True)
class Step:
    number: int
    name: str
    started: float | None
    ended: float | None
    output: Any
    error: str | None


@dataclass(frozen=True)
class Run:
    id: str
    vendor_id: str
    status: str
    outcome: str | None
    error: str | None
    worker: str | None
    created: float
    completed: float | None


class NoSuchRun(LookupError):
    pass


class RunStore:
    def __init__(self, engine: Engine) -> None:
        self._client = DBOSClient(
            system_database_engine=open_database(engine.database, engine.synchronous, pool=2),
            serializer=DBOSPortableJSONSerializer(),
            application_name=APP,
        )

    def start(self, vendor_id: str) -> str:
        """Queue a run. A vendor has one run: starting it again returns the same id."""
        run_id = f"onboard-{check_vendor_id(vendor_id)}"
        self._client.enqueue(
            {"queue_name": QUEUE, "workflow_name": WORKFLOW, "workflow_id": run_id}, vendor_id
        )
        return run_id

    def decide(self, run_id: str, approved: bool, reviewer: str) -> None:
        """Send the decision. The first one counts, and sending it again changes nothing."""
        self.run(run_id)
        self._client.send(
            run_id,
            {"approved": approved, "reviewer": reviewer[:100]},
            topic=DECISION,
            idempotency_key=f"{run_id}:{DECISION}",
        )

    def runs(self, limit: int = 100, only_open: bool = False) -> list[Run]:
        """The newest runs first."""
        status = ["ENQUEUED", "PENDING"] if only_open else None
        found = self._client.list_workflows(
            name=WORKFLOW, status=status, limit=limit, sort_desc=True
        )
        return [_run(w) for w in found]

    def run(self, run_id: str) -> Run:
        found = self._client.list_workflows(workflow_ids=[run_id])
        if not found:
            raise NoSuchRun(f"no run {run_id!r}")
        return _run(found[0])

    def steps(self, run_id: str) -> list[Step]:
        return [
            Step(
                s["function_id"],
                s["function_name"],
                _seconds(s["started_at_epoch_ms"]),
                _seconds(s["completed_at_epoch_ms"]),
                s["output"],
                str(s["error"]) if s["error"] else None,
            )
            for s in self._client.list_workflow_steps(run_id)
        ]

    def retry(self, run_id: str) -> int:
        """Run a failed run again from the step that failed, and return that step's number."""
        run = self.run(run_id)
        if run.status not in FINISHED or run.status == "SUCCESS":
            raise PermanentError(
                f"{run_id} is {run.status}; only a failed or cancelled run can retry"
            )
        steps = self.steps(run_id)
        failed = [s.number for s in steps if s.error]
        at = failed[-1] if failed else max((s.number for s in steps), default=0) + 1
        if failed:
            self._client.rewind_workflow(run_id, start_step=at, queue_name=QUEUE)
        else:
            self._client.resume_workflow(run_id, queue_name=QUEUE)
        return at

    def cancel(self, run_id: str) -> None:
        self.run(run_id)
        self._client.cancel_workflow(run_id)

    def close(self) -> None:
        self._client.destroy()


def waiting_for(run: Run, steps: list[Step]) -> Json | None:
    """The question a person still has to answer, or None."""
    if run.status != "PENDING":
        return None
    asked = [s for s in steps if s.name in _ASKS and not s.error]
    if not asked:
        return None
    answered = any(s.name == "DBOS.recv" and s.number > asked[-1].number for s in steps)
    memo = next((s.output for s in steps if s.name == "assess"), None)
    if answered:
        return None
    since = asked[-1].ended or time.time()
    return {"kind": _ASKS[asked[-1].name], "memo": memo, "since": since}


def _seconds(ms: int | None) -> float | None:
    return ms / 1000 if ms else None


def _run(w: Any) -> Run:
    args = w.input["args"] if w.input else ()
    return Run(
        id=w.workflow_id,
        vendor_id=str(args[0]) if args else "?",
        status=w.status,
        outcome=w.output if isinstance(w.output, str) else None,
        error=str(w.error) if w.error else None,
        worker=w.executor_id,
        created=(w.created_at or 0) / 1000,
        completed=_seconds(w.completed_at),
    )
