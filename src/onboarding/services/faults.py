"""Seeded faults: the same request meets the same fault in every run and in any order."""

from __future__ import annotations

import time
from collections import Counter
from dataclasses import dataclass, field
from random import Random

from pydantic import Field

from onboarding.config import Strict


class LlmFaults(Strict):
    """Shares of calls that go wrong, plus one outage in which every call fails."""

    rate_limited: float = Field(0, ge=0, le=1, description="429, nothing billed.")
    server_error: float = Field(0, ge=0, le=1, description="500, nothing billed.")
    slow: float = Field(0, ge=0, le=1, description="Answers after `slow_for`, and bills.")
    slow_for: float = Field(5, ge=0)
    latency: float = Field(0.02, ge=0)
    outage_at: float | None = Field(None, ge=0, description="Seconds after the start.")
    outage_for: float = Field(0, ge=0)


class RecordFaults(Strict):
    refused: float = Field(0, ge=0, le=1, description="Share of vendors refused for good (422).")
    unavailable: float = Field(0, ge=0, le=1, description="503 before anything is stored.")
    lost_reply: float = Field(0, ge=0, le=1, description="Stored, but the answer hangs.")
    hang_for: float = Field(5, ge=0)


@dataclass
class Dice:
    """Rolls once per attempt of a request. The n-th attempt always rolls the same number."""

    seed: int
    attempts: Counter[str] = field(default_factory=Counter)

    def roll(self, request: str) -> float:
        self.attempts[request] += 1
        return Random(f"{self.seed}|{request}|{self.attempts[request]}").random()

    def constant(self, name: str) -> float:
        return Random(f"{self.seed}|{name}").random()


@dataclass
class Clock:
    """Seconds since the experiment began, so an outage can be scheduled."""

    started: float = field(default_factory=time.monotonic)

    def now(self) -> float:
        return time.monotonic() - self.started
