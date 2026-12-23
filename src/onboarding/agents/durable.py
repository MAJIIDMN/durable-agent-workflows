"""The same agent as a DBOS workflow. Every step's result is stored before the next one starts."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from dbos import DBOS, DBOSConfig, DBOSPortableJSONSerializer

from onboarding.agents.database import open_database
from onboarding.agents.steps import Steps
from onboarding.config import Settings
from onboarding.core.errors import TransientError
from onboarding.core.stages import Json

APP = "vendor-onboarding"
QUEUE = "onboarding"
WORKFLOW = "onboard"
DECISION = "decision"

_steps: Steps
_settings: Settings
_on_start: Callable[[str], None]


async def _step(name: str, call: Callable[..., Awaitable[Any]], *args: Any) -> Any:
    policy = _settings.retry
    return await DBOS.run_step_async(
        {
            "name": name,
            "retries_allowed": True,
            "max_attempts": policy.attempts,
            "interval_seconds": policy.first_wait,
            "backoff_rate": policy.factor,
            "max_interval_seconds": policy.max_wait,
            "should_retry": lambda e: isinstance(e, TransientError),
        },
        call,
        *args,
    )


@DBOS.workflow(name=WORKFLOW)
async def onboard(vendor_id: str) -> str:
    run_id = DBOS.workflow_id
    _on_start(run_id)

    profile: Json = {"vendor_id": vendor_id}
    for document in await _step("gather", _steps.gather, vendor_id):
        profile |= await _step(f"extract {document['name']}", _steps.extract, document)
    if (await _step("screen", _steps.screen, profile))["hit"]:
        return "blocked"
    # Runs that passed this point before release 2 keep their old path.
    if _settings.release >= 2 and await DBOS.patch_async("check-bank"):
        profile["bank_ok"] = await _step("check bank", _steps.check_bank, profile)
    memo = await _step("assess", _steps.assess, profile)

    await _step("ask for approval", _steps.ask, run_id, "approval", memo)
    decision = await DBOS.recv_async(DECISION, _settings.approval.timeout)
    if decision is None:
        await _step("escalate", _steps.ask, run_id, "escalation", memo)
        decision = await DBOS.recv_async(DECISION, _settings.approval.escalation_timeout)
    if decision is None:
        return "expired"
    if not decision["approved"]:
        return "rejected"

    tried = []
    for service in ("crm", "erp"):
        key = f"{run_id}:{service}"
        tried.append((service, key))
        try:
            created = await _step(f"create {service}", _steps.create, service, profile, key)
        except Exception:
            # Out of attempts. The record may or may not exist, and voiding its key covers both.
            created = {"id": None}
        if created["id"] is None:
            for done, done_key in reversed(tried):
                await _step(f"void {done}", _steps.void, done, done_key)
            return "compensated"
    return "onboarded"


def launch(
    settings: Settings,
    worker: str,
    on_start: Callable[[str], None],
    adjust: Callable[[Steps], None] | None = None,
) -> None:
    """Start taking runs. A worker that returns under its old name picks up its unfinished runs.

    `adjust` can replace tools before the first run starts, which the tests use.
    """
    global _steps, _settings, _on_start
    _steps, _settings, _on_start = Steps(settings.tools), settings, on_start
    if adjust:
        adjust(_steps)
    engine = settings.engine
    config: DBOSConfig = {
        "name": APP,
        "system_database_url": f"sqlite:///{engine.database}",
        "system_database_engine": open_database(engine.database, engine.synchronous),
        # The default is pickle, which would let anyone who can write the file run code here.
        "serializer": DBOSPortableJSONSerializer(),
        "executor_id": worker,
        # Unlimited by default: 200 runs then ask for more threads than a small machine allows.
        "max_executor_threads": engine.threads,
        # Fixed, so that new releases recover old runs. `patch_async` keeps that safe.
        "application_version": "1",
        "notification_listener_polling_interval_sec": engine.poll,
        "log_level": "ERROR",
    }
    DBOS(config=config)
    DBOS.launch()
    DBOS.register_queue(
        QUEUE, worker_concurrency=engine.concurrency, polling_interval_sec=engine.poll
    )


def stop() -> None:
    DBOS.destroy()
