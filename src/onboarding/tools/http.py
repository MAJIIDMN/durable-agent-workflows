"""One way to call a JSON service and sort its failures into transient and permanent."""

from __future__ import annotations

from typing import Any

import httpx

from onboarding.core.errors import PermanentError, TransientError


class JsonClient:
    def __init__(self, base_url: str, timeout: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def post(
        self, path: str, body: dict[str, Any], headers: dict[str, str] | None = None
    ) -> dict[str, Any]:
        if self._client is None:
            # Created on first use so that it belongs to the event loop that runs the agent.
            # trust_env=False: a proxy variable must not redirect calls to local services.
            self._client = httpx.AsyncClient(timeout=self.timeout, trust_env=False)
        try:
            response = await self._client.post(self.base_url + path, json=body, headers=headers)
        except httpx.TransportError as e:
            raise TransientError(f"POST {path}: {type(e).__name__}") from e
        if response.status_code in (408, 425, 429) or response.status_code >= 500:
            raise TransientError(f"POST {path}: HTTP {response.status_code}")
        if response.is_error:
            raise PermanentError(f"POST {path}: HTTP {response.status_code} {response.text[:200]}")
        try:
            return response.json()
        except ValueError as e:
            raise TransientError(f"POST {path}: the answer is not JSON") from e
