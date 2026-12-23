"""A mock system of record. The CRM and the ERP are two instances of it."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel

from onboarding.services.faults import Dice, RecordFaults


@dataclass
class Record:
    id: str
    payload: dict[str, Any]
    key: str | None
    voided: bool = False


@dataclass
class RecordLedger:
    records: list[Record] = field(default_factory=list)
    # Keys voided before their create arrived. A late create must not bring the record back.
    tombstones: set[str] = field(default_factory=set)

    def active(self, vendor_id: str) -> list[Record]:
        return [r for r in self.records if not r.voided and r.payload["vendor_id"] == vendor_id]

    def by_key(self, key: str) -> Record | None:
        return next((r for r in self.records if r.key == key), None)


class _Create(BaseModel):
    model_config = {"extra": "allow"}
    vendor_id: str


class _Void(BaseModel):
    key: str | None = None
    record_id: str | None = None


def create_records(name: str, ledger: RecordLedger, faults: RecordFaults, seed: int = 0) -> FastAPI:
    app = FastAPI(title=name)
    dice = Dice(seed)

    @app.post("/records", status_code=201)
    async def create(
        body: _Create, response: Response, idempotency_key: Annotated[str | None, Header()] = None
    ) -> dict[str, str]:
        payload = body.model_dump()
        if dice.constant(f"{name}|refused|{body.vendor_id}") < faults.refused:
            raise HTTPException(422, f"{name} does not accept this vendor")
        luck = dice.roll(f"{name}|{body.vendor_id}")
        if luck < faults.unavailable:
            raise HTTPException(503, f"{name} is unavailable")
        if idempotency_key in ledger.tombstones:
            raise HTTPException(409, "this key was voided")
        known = ledger.by_key(idempotency_key) if idempotency_key else None
        if known and known.voided:
            raise HTTPException(409, "this key was voided")
        if known and known.payload != payload:
            raise HTTPException(409, "this key was used for another payload")
        if known:
            response.status_code = 200
            return {"id": known.id}
        record = Record(f"{name}-{len(ledger.records) + 1}", payload, idempotency_key)
        ledger.records.append(record)
        if luck < faults.unavailable + faults.lost_reply:
            await asyncio.sleep(faults.hang_for)
        return {"id": record.id}

    @app.post("/records/void")
    async def void(body: _Void) -> dict[str, int]:
        if body.key is None and body.record_id is None:
            raise HTTPException(422, "name a key or a record_id")
        if dice.roll(f"{name}|void|{body.key or body.record_id}") < faults.unavailable:
            raise HTTPException(503, f"{name} is unavailable")
        found = [
            r
            for r in ledger.records
            if (body.key and r.key == body.key) or (body.record_id and r.id == body.record_id)
        ]
        for record in found:
            record.voided = True
        if body.key and not found:
            ledger.tombstones.add(body.key)
        return {"voided": len(found)}

    @app.get("/records")
    async def records(vendor_id: str | None = None) -> list[dict[str, Any]]:
        return [
            {"id": r.id, "key": r.key, "voided": r.voided, **r.payload}
            for r in ledger.records
            if vendor_id in (None, r.payload["vendor_id"])
        ]

    return app
