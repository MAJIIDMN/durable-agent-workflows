"""Runs one system through one scenario and compares the result with what should have happened."""

from __future__ import annotations

import asyncio
import gc
import math
import tempfile
import time
from collections import Counter
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from onboarding.chaos.plan import Plan, Scenario, System, Vendor, draw_vendors
from onboarding.config import Settings, Tools
from onboarding.core.registry import StageSpec
from onboarding.fleet.fleets import DurableFleet, Fleet, PlainFleet
from onboarding.services.desk import Ask, DeskLedger, create_desk
from onboarding.services.faults import Clock, Dice, RecordFaults
from onboarding.services.llm import LlmLedger, create_llm
from onboarding.services.records import RecordLedger, create_records
from onboarding.services.serve import serving

LOOK_EVERY = 0.5
PAUSE = 5


class Frozen(Exception):
    """The machine kept the experiment from running, so its timings mean nothing."""


class World:
    """Everything outside the agent. It keeps its own books, so no system can grade itself."""

    def __init__(self, plan: Plan, scenario: Scenario) -> None:
        self.plan, self.scenario = plan, scenario
        self.llm, self.desk = LlmLedger(), DeskLedger()
        self.crm, self.erp = RecordLedger(), RecordLedger()
        self.clock = Clock()

    @asynccontextmanager
    async def open(self) -> AsyncIterator[dict[str, str]]:
        seed, faults = self.plan.seed, self.scenario.records
        # Only the ERP refuses vendors for good, so that there is a CRM record to undo.
        crm_faults = faults.model_copy(update={"refused": 0})
        apps: dict[str, tuple[Any, int]] = {
            "llm": (create_llm(self.llm, self.scenario.llm, seed, self.clock), 0),
            "crm": (create_records("crm", self.crm, crm_faults, seed), 0),
            "erp": (create_records("erp", self.erp, faults, seed), 0),
            "desk": (create_desk(self.desk), 0),
        }
        async with serving(apps) as urls:
            yield urls


def refuses(seed: int, faults: RecordFaults, vendor_id: str) -> bool:
    return Dice(seed).constant(f"erp|refused|{vendor_id}") < faults.refused


def agent_settings(
    plan: Plan, scenario: Scenario, urls: dict[str, str], sanctioned: list[str], folder: Path
) -> Settings:
    def http(name: str) -> StageSpec:
        impl = "openai_compatible" if name == "llm" else "http"
        return StageSpec(impl=impl, params={"base_url": urls[name], "timeout": plan.call_timeout})

    return Settings(
        release=1 if scenario.deploy_at is not None else 2,
        tools=Tools(
            documents=StageSpec(impl="synthetic", params={"sanctioned": sanctioned}),
            llm=http("llm"),
            screener=StageSpec(impl="local_list"),
            crm=http("crm"),
            erp=http("erp"),
            desk=http("desk"),
        ),
        retry=plan.retry,
        approval=scenario.approval,
        engine=plan.engine.model_copy(update={"database": folder / "engine.sqlite"}),
    )


def build(system: System, settings: Settings, workers: int) -> Fleet:
    if system.kind == "durable":
        return DurableFleet(settings, workers)
    return PlainFleet(settings, workers, resubmit=system.resubmit, keys=system.keys)


async def run_experiment(plan: Plan, system: System, scenario: Scenario) -> dict[str, Any] | None:
    """Starts over when the machine froze for longer than `max_stall`, before any result is known.

    A frozen machine makes calls time out that no scenario asked for. If every attempt froze,
    there is no result.
    """
    # A full collection reads the whole heap, which freezes a machine that swaps.
    gc.collect()
    gc.freeze()
    for attempt in range(1, plan.attempts + 1):
        try:
            return await _run_once(plan, system, scenario) | {"attempts": attempt}
        except Frozen:
            await asyncio.sleep(PAUSE)
    return None


async def _run_once(plan: Plan, system: System, scenario: Scenario) -> dict[str, Any]:
    world = World(plan, scenario)
    vendors = draw_vendors(plan, scenario, lambda v: refuses(plan.seed, scenario.records, v))
    by_run = {f"onboard-{v.id}": v for v in vendors}
    parent = plan.folder if plan.folder and plan.folder.is_dir() else None
    with tempfile.TemporaryDirectory(prefix="durable-agent-", dir=parent) as folder:
        async with world.open() as urls:
            sanctioned = [v.id for v in vendors if v.sanctioned]
            settings = agent_settings(plan, scenario, urls, sanctioned, Path(folder))
            fleet = build(system, settings, plan.workers)
            try:
                await fleet.start()
                work = _drive(plan, scenario, world, fleet, by_run)
                stalls = await _watched(work, plan.max_stall)
                took = world.clock.now()
            finally:
                await fleet.close()
    return measure(by_run, fleet, world) | {
        "seconds": round(took, 1),
        "longest_stall": round(max(stalls), 2),
    }


async def _watched(work: Coroutine[Any, Any, None], max_stall: float) -> list[float]:
    """Do the work and note how much later than asked this process woke up meanwhile."""
    stalls, task = [0.0], asyncio.create_task(work)
    while not task.done():
        asleep = time.monotonic()
        await asyncio.wait([task], timeout=0.05)
        stalls.append(time.monotonic() - asleep - 0.05)
        if stalls[-1] > max_stall:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise Frozen
    task.result()
    return stalls


async def _drive(
    plan: Plan, scenario: Scenario, world: World, fleet: Fleet, by_run: dict[str, Vendor]
) -> None:
    """Submit the runs, answer the requests and break things, until every run is settled."""
    clock = world.clock
    clock.started = time.monotonic()

    async def at(moment: float, work: Any, *args: Any) -> None:
        await asyncio.sleep(max(0, moment - clock.now()))
        await work(*args)

    async def answer(ask: Ask) -> None:
        vendor = by_run[ask.run_id]
        await asyncio.sleep(vendor.delay)
        await fleet.decide(ask.run_id, vendor.approved)

    async def replace(names: list[str], release: int | None = None) -> None:
        for name in names:
            await fleet.kill(name)
        if release:
            fleet.settings = fleet.settings.model_copy(update={"release": release})
        await asyncio.sleep(plan.restart_after)
        await fleet.start(names)

    async with asyncio.TaskGroup() as tasks:
        started: list[asyncio.Task[None]] = []

        def spawn(work: Any) -> None:
            started.append(tasks.create_task(work))

        def on_ask(ask: Ask) -> None:
            answers = by_run[ask.run_id].answers
            if answers == "first ask" or (answers == "escalation" and ask.kind == "escalation"):
                spawn(answer(ask))

        world.desk.on_ask = on_ask
        for n, (run_id, vendor) in enumerate(by_run.items()):
            spawn(at(n * plan.arrive_within / plan.runs, fleet.submit, run_id, vendor.id))
        for n, moment in enumerate(scenario.kill_at):
            spawn(at(moment, replace, [fleet.names[n % plan.workers]]))
        if scenario.deploy_at is not None:
            spawn(at(scenario.deploy_at, replace, fleet.names, 2))

        try:
            while clock.now() < plan.give_up_after:
                await asyncio.sleep(LOOK_EVERY)
                await fleet.look()
                if len(fleet.runs) == plan.runs and all(r.settled for r in fleet.runs.values()):
                    break
        finally:
            # Requests still arrive while an abandoned attempt winds down.
            world.desk.on_ask = None
        for task in started:
            task.cancel()


def measure(by_run: dict[str, Vendor], fleet: Fleet, world: World) -> dict[str, Any]:
    done, duplicates, orphans = set(), 0, 0
    outcomes: Counter[str] = Counter()
    for run_id, vendor in by_run.items():
        run = fleet.runs.get(run_id)
        outcome = run.outcome if run else None
        outcomes[outcome or "unfinished"] += 1
        active = [len(books.active(vendor.id)) for books in (world.crm, world.erp)]
        duplicates += sum(max(0, n - 1) for n in active)
        if outcome != "onboarded":
            orphans += sum(1 for n in active if n)
        if outcome == vendor.expected and active == [int(outcome == "onboarded")] * 2:
            done.add(vendor.id)

    # A prompt needs one answer. Whatever else was billed was wasted, and so was a lost run.
    billed = sum(c.tokens for c in world.llm.charges)
    needed = sum({c.prompt: c.tokens for c in world.llm.charges if c.vendor_id in done}.values())
    asks = Counter((a.run_id, a.kind) for a in world.desk.asks)
    durations = [r.ended - r.submitted for r in fleet.runs.values() if r.ended and r.outcome]
    interrupted, recovery = 0, []
    for run_id, killed_at in fleet.interruptions:
        run = fleet.runs[run_id]
        if run.ended and run.ended <= killed_at:
            continue
        interrupted += 1
        if later := [t for t, _ in run.started if t > killed_at]:
            recovery.append(later[0] - killed_at)
    return {
        "runs": len(by_run),
        "completed": len(done),
        "outcomes": dict(sorted(outcomes.items())),
        "duplicates": duplicates,
        "orphans": orphans,
        "asked_again": sum(n - 1 for n in asks.values()),
        "tokens_billed": billed,
        "tokens_wasted": billed - needed,
        "interrupted": interrupted,
        "resumed": len(recovery),
        "recovery_p50": _quantile(recovery, 0.5),
        "recovery_max": _quantile(recovery, 1),
        "duration_p50": _quantile(durations, 0.5),
        "duration_p95": _quantile(durations, 0.95),
    }


def _quantile(values: list[float], q: float) -> float | None:
    """The nearest-rank quantile."""
    if not values:
        return None
    return round(sorted(values)[max(0, math.ceil(q * len(values)) - 1)], 2)
