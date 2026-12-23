"""Everything needed to try the durable agent on one machine."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from onboarding.agents.store import RunStore
from onboarding.config import Settings
from onboarding.fleet.fleets import DurableFleet
from onboarding.services.desk import DeskLedger, create_desk
from onboarding.services.faults import LlmFaults, RecordFaults
from onboarding.services.llm import LlmLedger, create_llm
from onboarding.services.records import RecordLedger, create_records
from onboarding.services.serve import serving
from onboarding.ui.app import create_ui


async def run_demo(
    settings: Settings, port: int, stop: asyncio.Event, say: Callable[[str], None]
) -> None:
    fleet = DurableFleet(settings, workers=1)
    [name] = fleet.names
    apps: dict[str, tuple[Any, int]] = {
        "llm": (create_llm(LlmLedger(), LlmFaults(latency=1)), port + 1),
        "crm": (create_records("crm", RecordLedger(), RecordFaults()), port + 2),
        "erp": (create_records("erp", RecordLedger(), RecordFaults()), port + 3),
        "desk": (create_desk(DeskLedger()), port + 4),
    }
    try:
        async with serving(apps):
            await fleet.start()
            store = RunStore(settings.engine)
            async with serving({"page": (create_ui(store), port)}) as urls:
                say(f"open {urls['page']}")
                say(f"worker running: kill -9 {fleet.pid(name)}")
                while not stop.is_set():
                    if not fleet.alive(name):
                        say("the worker died, starting another one")
                        await fleet.kill(name)
                        await fleet.start()
                        say(f"worker running: kill -9 {fleet.pid(name)}")
                    await asyncio.sleep(0.2)
            store.close()
    finally:
        await fleet.close()
