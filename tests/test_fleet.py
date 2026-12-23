"""Real worker processes. Slow to start, so each test covers a whole story."""

from __future__ import annotations

import asyncio

import pytest

from onboarding.config import Settings
from onboarding.core.registry import StageSpec
from onboarding.fleet.fleets import PlainFleet


def test_a_worker_that_cannot_start_is_an_error_and_not_a_wait(settings: Settings):
    tools = settings.tools.model_copy(update={"desk": StageSpec(impl="missing")})
    fleet = PlainFleet(settings.model_copy(update={"tools": tools}), workers=1)

    async def go() -> None:
        try:
            with pytest.raises(RuntimeError, match="worker-0 stopped while starting"):
                await asyncio.wait_for(fleet.start(), 50)
        finally:
            await fleet.close()

    asyncio.run(go())
