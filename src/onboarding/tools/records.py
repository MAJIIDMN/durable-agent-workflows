"""Client for the CRM and ERP services."""

from __future__ import annotations

from onboarding.core.registry import register
from onboarding.core.stages import Json
from onboarding.tools.http import JsonClient


class HttpRecords:
    def __init__(self, base_url: str, timeout: float = 10) -> None:
        self.http = JsonClient(base_url, timeout)

    async def create(self, payload: Json, key: str | None) -> str:
        headers = {"Idempotency-Key": key} if key else None
        return str((await self.http.post("/records", payload, headers))["id"])

    async def void(self, *, key: str | None = None, record_id: str | None = None) -> None:
        await self.http.post("/records/void", {"key": key, "record_id": record_id})


register("crm", "http")(HttpRecords)
register("erp", "http")(HttpRecords)
