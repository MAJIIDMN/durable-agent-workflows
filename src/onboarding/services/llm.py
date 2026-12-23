"""A fake model server: deterministic answers, token accounting and faults on request."""

from __future__ import annotations

import asyncio
import hashlib
import re
from dataclasses import dataclass, field
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from onboarding.services.faults import Clock, Dice, LlmFaults
from onboarding.tools.fake_model import answer, tokens

_VENDOR = re.compile(r"(?:Vendor reference: *|\"vendor_id\": *\")([A-Za-z0-9-]+)")


@dataclass(frozen=True)
class Charge:
    vendor_id: str | None
    prompt: str
    tokens: int


@dataclass
class LlmLedger:
    """Every call that was billed. An answer nobody waited for is billed too."""

    charges: list[Charge] = field(default_factory=list)
    refused: int = 0


class _Message(BaseModel):
    role: str
    content: str


class _Request(BaseModel):
    model: str
    messages: list[_Message]


def create_llm(
    ledger: LlmLedger, faults: LlmFaults, seed: int = 0, clock: Clock | None = None
) -> FastAPI:
    app = FastAPI(title="fake model")
    dice, clock = Dice(seed), clock or Clock()

    @app.post("/chat/completions")
    async def complete(request: _Request) -> dict[str, Any]:
        text = "\n".join(m.content for m in request.messages)
        prompt = hashlib.sha256(text.encode()).hexdigest()[:16]
        start = faults.outage_at
        if start is not None and start <= clock.now() < start + faults.outage_for:
            ledger.refused += 1
            raise HTTPException(500, "outage")
        luck = dice.roll(prompt)
        if luck < faults.rate_limited:
            ledger.refused += 1
            raise HTTPException(429, "rate limited")
        if luck < faults.rate_limited + faults.server_error:
            ledger.refused += 1
            raise HTTPException(500, "server error")
        slow = luck < faults.rate_limited + faults.server_error + faults.slow
        reply = answer(request.messages[0].content, request.messages[-1].content)
        prompt_tokens, reply_tokens = tokens(text), tokens(reply)
        vendor = _VENDOR.search(text)
        ledger.charges.append(
            Charge(vendor[1] if vendor else None, prompt, prompt_tokens + reply_tokens)
        )
        await asyncio.sleep(faults.slow_for if slow else faults.latency)
        return {
            "object": "chat.completion",
            "model": request.model,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": reply},
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": reply_tokens,
                "total_tokens": prompt_tokens + reply_tokens,
            },
        }

    return app
