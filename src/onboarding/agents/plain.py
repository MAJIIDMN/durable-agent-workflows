"""The agent as an ordinary async function. Everything it knows is in memory."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from onboarding.agents.steps import Steps
from onboarding.config import Retry, Settings
from onboarding.core.errors import TransientError
from onboarding.core.stages import Json


async def with_retry(policy: Retry, call: Callable[..., Awaitable[Any]], *args: Any) -> Any:
    wait = policy.first_wait
    for attempt in range(1, policy.attempts + 1):
        try:
            return await call(*args)
        except TransientError:
            if attempt == policy.attempts:
                raise
            await asyncio.sleep(wait)
            wait = min(wait * policy.factor, policy.max_wait)


class Inbox:
    """Decisions by run id. One that arrives early waits here for its run."""

    def __init__(self) -> None:
        self._waiting: dict[str, asyncio.Future[Json]] = {}

    def _slot(self, run_id: str) -> asyncio.Future[Json]:
        return self._waiting.setdefault(run_id, asyncio.get_running_loop().create_future())

    def deliver(self, run_id: str, decision: Json) -> None:
        if not (slot := self._slot(run_id)).done():
            slot.set_result(decision)

    async def wait(self, run_id: str, timeout: float) -> Json | None:
        try:
            return await asyncio.wait_for(asyncio.shield(self._slot(run_id)), timeout)
        except TimeoutError:
            return None


async def onboard(
    run_id: str, vendor_id: str, steps: Steps, inbox: Inbox, settings: Settings, keys: bool = False
) -> str:
    async def step(call: Callable[..., Awaitable[Any]], *args: Any) -> Any:
        return await with_retry(settings.retry, call, *args)

    profile: Json = {"vendor_id": vendor_id}
    for document in await step(steps.gather, vendor_id):
        profile |= await step(steps.extract, document)
    if (await step(steps.screen, profile))["hit"]:
        return "blocked"
    if settings.release >= 2:
        profile["bank_ok"] = await step(steps.check_bank, profile)
    memo = await step(steps.assess, profile)

    await step(steps.ask, run_id, "approval", memo)
    decision = await inbox.wait(run_id, settings.approval.timeout)
    if decision is None:
        await step(steps.ask, run_id, "escalation", memo)
        decision = await inbox.wait(run_id, settings.approval.escalation_timeout)
    if decision is None:
        return "expired"
    if not decision["approved"]:
        return "rejected"

    created: list[tuple[str, str | None, str | None]] = []
    for service in ("crm", "erp"):
        key = f"{run_id}:{service}" if keys else None
        try:
            record_id = (await step(steps.create, service, profile, key))["id"]
        except TransientError:
            # Out of attempts. The record may exist, and only a key can still find it.
            record_id = None
            created.append((service, key, None))
        if record_id is None:
            for done, done_key, done_id in reversed(created):
                if done_key or done_id:
                    await step(steps.void, done, done_key, done_id)
            return "compensated"
        created.append((service, key, record_id))
    return "onboarded"
