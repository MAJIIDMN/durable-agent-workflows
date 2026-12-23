"""A mock inbox for the people who approve vendors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from fastapi import FastAPI
from pydantic import BaseModel


class Ask(BaseModel):
    run_id: str
    kind: str
    memo: str


@dataclass
class DeskLedger:
    asks: list[Ask] = field(default_factory=list)
    on_ask: Callable[[Ask], None] | None = None


def create_desk(ledger: DeskLedger) -> FastAPI:
    app = FastAPI(title="review desk")

    @app.post("/requests", status_code=201)
    async def request(ask: Ask) -> dict[str, int]:
        ledger.asks.append(ask)
        if ledger.on_ask:
            ledger.on_ask(ask)
        return {"position": len(ledger.asks)}

    @app.get("/requests")
    async def requests() -> list[Ask]:
        return ledger.asks

    return app
