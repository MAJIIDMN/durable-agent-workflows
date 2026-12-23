"""What runs inside a worker process. It talks to its parent through one pipe."""

from __future__ import annotations

import asyncio
import os
from multiprocessing.connection import Connection
from typing import Any

from onboarding.agents import durable, plain
from onboarding.agents.steps import Steps
from onboarding.config import Settings


def durable_worker(name: str, settings: dict[str, Any], pipe: Connection) -> None:
    """Runs come from the database. The pipe only reports, and its end means the parent is gone."""
    durable.launch(
        Settings.model_validate(settings), name, lambda run_id: _tell(pipe, "running", run_id)
    )
    _tell(pipe, "ready", name)
    while True:
        try:
            pipe.recv()
        except (EOFError, OSError):
            os._exit(0)


def plain_worker(name: str, settings: dict[str, Any], keys: bool, pipe: Connection) -> None:
    """Runs and decisions come through the pipe and live in this process only."""
    asyncio.run(_plain(name, Settings.model_validate(settings), keys, pipe))


async def _plain(name: str, settings: Settings, keys: bool, pipe: Connection) -> None:
    steps, inbox = Steps(settings.tools), plain.Inbox()
    tasks: set[asyncio.Task[None]] = set()

    async def work(run_id: str, vendor_id: str) -> None:
        _tell(pipe, "running", run_id)
        try:
            outcome = await plain.onboard(run_id, vendor_id, steps, inbox, settings, keys)
        except Exception as e:
            _tell(pipe, "failed", run_id, repr(e))
        else:
            _tell(pipe, "finished", run_id, outcome)

    def receive() -> None:
        try:
            kind, run_id, value = pipe.recv()
        except (EOFError, OSError):
            os._exit(0)
        if kind == "start":
            task = asyncio.create_task(work(run_id, value))
            tasks.add(task)
            task.add_done_callback(tasks.discard)
        else:
            inbox.deliver(run_id, value)

    asyncio.get_running_loop().add_reader(pipe.fileno(), receive)
    _tell(pipe, "ready", name)
    await asyncio.Event().wait()


def _tell(pipe: Connection, *event: Any) -> None:
    try:
        pipe.send(event)
    except OSError:
        os._exit(0)
