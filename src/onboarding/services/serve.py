"""Runs several small apps in one event loop, each on its own local port."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from typing import Any

import uvicorn


class _Server(uvicorn.Server):
    @contextmanager
    def capture_signals(self) -> Iterator[None]:
        """Several servers share the process, so the caller handles Ctrl+C."""
        yield


@asynccontextmanager
async def serving(apps: dict[str, tuple[Any, int]]) -> AsyncIterator[dict[str, str]]:
    """Serve `{name: (app, port)}` on 127.0.0.1 and yield `{name: base url}`. Port 0 picks one."""
    servers, tasks, urls = [], [], {}
    try:
        for name, (app, port) in apps.items():
            config = uvicorn.Config(
                app, host="127.0.0.1", port=port, log_level="error", timeout_graceful_shutdown=1
            )
            server = _Server(config)
            task = asyncio.create_task(server.serve())
            servers.append(server)
            tasks.append(task)
            while not server.started:
                if task.done():
                    task.result()
                    raise OSError(f"{name} did not start on port {port}")
                await asyncio.sleep(0.01)
            bound = server.servers[0].sockets[0].getsockname()[1]
            urls[name] = f"http://127.0.0.1:{bound}"
        yield urls
    finally:
        # Requests that still hang are cancelled now, and uvicorn would log each as an error.
        log = logging.getLogger("uvicorn.error")
        log.setLevel(logging.CRITICAL)
        for server in servers:
            server.should_exit = True
        await asyncio.gather(*tasks, return_exceptions=True)
