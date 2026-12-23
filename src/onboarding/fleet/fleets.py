"""The systems under test: worker processes of one kind, and how work reaches them."""

from __future__ import annotations

import asyncio
import multiprocessing
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from multiprocessing.connection import Connection
from typing import Any

from onboarding.agents.store import FINISHED, RunStore
from onboarding.config import Settings
from onboarding.fleet import worker

_context = multiprocessing.get_context("forkserver")
_context.set_forkserver_preload(["onboarding.fleet.preload"])


@dataclass
class Progress:
    """What the experiment can see of one run."""

    submitted: float
    # When and on which worker the run began, once per attempt or resume.
    started: list[tuple[float, str]] = field(default_factory=list)
    ended: float | None = None
    outcome: str | None = None
    error: str | None = None
    lost: bool = False

    @property
    def settled(self) -> bool:
        return self.lost or self.ended is not None


class Fleet:
    """Starts, kills and replaces workers. Subclasses decide what a lost worker means."""

    def __init__(self, settings: Settings, workers: int) -> None:
        self.settings = settings
        self.names = [f"worker-{i}" for i in range(workers)]
        self.runs: dict[str, Progress] = {}
        # (run, time) for every run that was on a worker when it was killed.
        self.interruptions: list[tuple[str, float]] = []
        self._processes: dict[str, Any] = {}
        self._pipes: dict[str, Connection] = {}
        self._ready: dict[str, asyncio.Event] = {}
        # Killed on purpose and not started again yet.
        self._down: set[str] = set()

    def _target(self) -> tuple[Callable[..., None], tuple[Any, ...]]:
        raise NotImplementedError

    async def submit(self, run_id: str, vendor_id: str) -> None:
        raise NotImplementedError

    async def decide(self, run_id: str, approved: bool) -> None:
        raise NotImplementedError

    async def look(self) -> None:
        """Bring `runs` up to date."""

    def _lost(self, name: str) -> None:
        """A worker is gone, and so is everything it held in memory."""

    async def start(self, names: list[str] | None = None) -> None:
        names = names or self.names
        for name in names:
            await self._spawn(name)
        for name in names:
            while not self._ready[name].is_set() and name not in self._down:
                if not self.alive(name):
                    raise RuntimeError(f"{name} stopped while starting")
                await asyncio.sleep(0.02)

    async def _spawn(self, name: str) -> None:
        ours, theirs = _context.Pipe()
        target, extra = self._target()
        settings = self.settings.model_dump(mode="json")
        process = _context.Process(
            target=target, args=(name, settings, *extra, theirs), daemon=True, name=name
        )
        self._ready.setdefault(name, asyncio.Event()).clear()
        await asyncio.to_thread(process.start)
        theirs.close()
        self._processes[name], self._pipes[name] = process, ours
        self._down.discard(name)
        asyncio.get_running_loop().add_reader(ours.fileno(), self._read, name, ours)

    def _read(self, name: str, pipe: Connection) -> None:
        try:
            while pipe.poll():
                self._event(name, *pipe.recv())
        except (EOFError, OSError):
            asyncio.get_running_loop().remove_reader(pipe.fileno())
            pipe.close()

    def _event(self, name: str, kind: str, *details: Any) -> None:
        if kind == "ready":
            self._ready[name].set()
        elif kind == "running" and details[0] in self.runs:
            self.runs[details[0]].started.append((time.time(), name))

    async def kill(self, name: str) -> None:
        """SIGKILL: no handler runs and nothing is flushed."""
        self.interruptions += [
            (run_id, time.time())
            for run_id, run in self.runs.items()
            if not run.settled and run.started and run.started[-1][1] == name
        ]
        self._down.add(name)
        self._processes[name].kill()
        await asyncio.to_thread(self._processes[name].join)
        self._lost(name)

    def alive(self, name: str) -> bool:
        return self._processes[name].is_alive()

    def pid(self, name: str) -> int:
        return self._processes[name].pid

    async def close(self) -> None:
        for name in list(self._processes):
            await self.kill(name)
        for pipe in self._pipes.values():
            if not pipe.closed:
                asyncio.get_running_loop().remove_reader(pipe.fileno())
                pipe.close()


class PlainFleet(Fleet):
    """Runs live in memory. `resubmit` starts lost and failed runs again from the beginning."""

    def __init__(
        self, settings: Settings, workers: int, *, resubmit: bool = False, keys: bool = False
    ) -> None:
        super().__init__(settings, workers)
        self.resubmit, self.keys = resubmit, keys
        self._vendor: dict[str, str] = {}
        self._owner: dict[str, str] = {}
        # Runs a live worker holds. Without this a run could be handed over twice.
        self._held: set[str] = set()

    def _target(self) -> tuple[Callable[..., None], tuple[Any, ...]]:
        return worker.plain_worker, (self.keys,)

    async def submit(self, run_id: str, vendor_id: str) -> None:
        self.runs[run_id] = Progress(time.time())
        self._vendor[run_id] = vendor_id
        self._owner[run_id] = self.names[len(self.runs) % len(self.names)]
        self._hand_over(run_id)

    def _hand_over(self, run_id: str) -> None:
        """While the worker is down this does nothing. `look` tries again."""
        name = self._owner[run_id]
        if run_id not in self._held and self._ready[name].is_set():
            self._held.add(run_id)
            self._send(name, "start", run_id, self._vendor[run_id])

    def _send(self, name: str, *message: Any) -> None:
        try:
            self._pipes[name].send(message)
        except (OSError, ValueError):
            """The worker died a moment ago. `_lost` deals with its runs."""

    async def decide(self, run_id: str, approved: bool) -> None:
        self._send(self._owner[run_id], "decide", run_id, {"approved": approved})

    async def look(self) -> None:
        for run_id, run in self.runs.items():
            if not run.settled:
                self._hand_over(run_id)

    def _event(self, name: str, kind: str, *details: Any) -> None:
        super()._event(name, kind, *details)
        if kind not in ("finished", "failed"):
            return
        run_id, result = details
        run = self.runs[run_id]
        self._held.discard(run_id)
        if kind == "finished":
            run.ended, run.outcome = time.time(), result
        elif not self.resubmit:
            run.ended, run.error = time.time(), result

    def _lost(self, name: str) -> None:
        self._ready[name].clear()
        for run_id in [r for r in self._held if self._owner[r] == name]:
            self._held.discard(run_id)
            self.runs[run_id].lost = not self.resubmit


class DurableFleet(Fleet):
    """Runs live in the database. A replacement worker finds them there."""

    def __init__(self, settings: Settings, workers: int) -> None:
        super().__init__(settings, workers)
        self._store: RunStore | None = None

    def _target(self) -> tuple[Callable[..., None], tuple[Any, ...]]:
        return worker.durable_worker, ()

    @property
    def store(self) -> RunStore:
        if self._store is None:
            self._store = RunStore(self.settings.engine)
        return self._store

    async def submit(self, run_id: str, vendor_id: str) -> None:
        self.runs[run_id] = Progress(time.time())
        await asyncio.to_thread(self.store.start, vendor_id)

    async def decide(self, run_id: str, approved: bool) -> None:
        await asyncio.to_thread(self.store.decide, run_id, approved, "reviewer")

    async def look(self) -> None:
        for found in await asyncio.to_thread(self.store.runs, len(self.runs) + 1):
            run = self.runs[found.id]
            if run.settled or found.status not in FINISHED:
                continue
            if found.status == "SUCCESS":
                run.ended, run.outcome = found.completed, found.outcome
            else:
                await asyncio.to_thread(self.store.retry, found.id)

    async def close(self) -> None:
        await super().close()
        if self._store:
            self._store.close()
