"""Ways to tell a person that a run needs a decision."""

from __future__ import annotations

import logging

from onboarding.core.registry import register
from onboarding.tools.http import JsonClient

log = logging.getLogger(__name__)


@register("desk", "http")
class HttpDesk:
    """Posts each request to a service, for example a chat webhook."""

    def __init__(self, base_url: str, timeout: float = 10) -> None:
        self.http = JsonClient(base_url, timeout)

    async def ask(self, run_id: str, kind: str, memo: str) -> None:
        await self.http.post("/requests", {"run_id": run_id, "kind": kind, "memo": memo})


@register("desk", "log")
class LogDesk:
    """Writes a log line. The web page lists pending decisions anyway."""

    async def ask(self, run_id: str, kind: str, memo: str) -> None:
        log.warning("%s needed for %s: %s", kind, run_id, memo)
