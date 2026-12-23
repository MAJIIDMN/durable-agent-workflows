"""What an experiment does: the systems, the faults and how the reviewers behave."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from random import Random
from typing import Any, Literal

from pydantic import Field

from onboarding.config import Approval, Engine, Retry, Strict, merge, override, read_yaml
from onboarding.core.errors import SettingsError
from onboarding.services.faults import LlmFaults, RecordFaults


class Reviewers(Strict):
    delay: tuple[float, float] = Field((0.2, 0.8), description="Seconds to answer, from and to.")
    reject: float = Field(0.1, ge=0, le=1)
    late: float = Field(0, ge=0, le=1, description="Share that answers only the escalation.")
    never: float = Field(0, ge=0, le=1, description="Share that nobody ever answers.")


class Scenario(Strict):
    title: str
    kill_at: list[float] = Field(default_factory=list, description="SIGKILL one worker, in turn.")
    deploy_at: float | None = Field(None, description="Stop every worker, start release 2.")
    llm: LlmFaults = LlmFaults()
    records: RecordFaults = RecordFaults()
    reviewers: Reviewers = Reviewers()
    approval: Approval = Approval(timeout=120, escalation_timeout=120)


class System(Strict):
    title: str
    kind: Literal["plain", "durable"]
    resubmit: bool = False
    keys: bool = False


class Plan(Strict):
    seed: int = 7
    runs: int = Field(200, ge=1)
    arrive_within: float = Field(5, gt=0, description="Runs start evenly over these seconds.")
    workers: int = Field(2, ge=1)
    restart_after: float = Field(0.5, ge=0, description="Seconds until a dead worker is replaced.")
    give_up_after: float = Field(120, gt=0, description="Runs still open by then count as lost.")
    sanctioned: float = Field(0.03, ge=0, le=1)
    folder: Path | None = Field(
        None, description="Where the engine's database lives. Ignored when it does not exist."
    )
    max_stall: float = Field(
        1, gt=0, description="A row starts over when the machine froze for longer than this."
    )
    attempts: int = Field(10, ge=1, description="The last attempt counts, frozen or not.")
    call_timeout: float = Field(3, gt=0, description="Seconds the agent waits for an answer.")
    retry: Retry = Retry()
    engine: Engine = Engine()
    systems: dict[str, System]
    scenarios: dict[str, Scenario]

    def pick(self, systems: list[str] | None, scenarios: list[str] | None) -> Plan:
        for wanted, known in ((systems, self.systems), (scenarios, self.scenarios)):
            for name in wanted or []:
                if name not in known:
                    raise SettingsError(f"unknown {name!r}; choose from {', '.join(known)}")
        return self.model_copy(
            update={
                "systems": {k: v for k, v in self.systems.items() if not systems or k in systems},
                "scenarios": {
                    k: v for k, v in self.scenarios.items() if not scenarios or k in scenarios
                },
            }
        )


def load_plan(path: str | Path, overrides: list[str] | None = None) -> Plan:
    data: dict[str, Any] = read_yaml(path)
    if base := data.pop("extends", None):
        data = merge(read_yaml(Path(path).parent / base), data)
    return Plan.model_validate(override(data, overrides))


@dataclass(frozen=True)
class Vendor:
    """One vendor and what must happen to it. Fixed by the seed, whatever system runs it."""

    id: str
    sanctioned: bool
    answers: Literal["first ask", "escalation", "never"]
    approved: bool
    delay: float
    refused: bool

    @property
    def expected(self) -> str:
        if self.sanctioned:
            return "blocked"
        if self.answers == "never":
            return "expired"
        if not self.approved:
            return "rejected"
        return "compensated" if self.refused else "onboarded"


def draw_vendors(plan: Plan, scenario: Scenario, refused: Any) -> list[Vendor]:
    """`refused(vendor_id)` says whether the ERP will turn this vendor down for good."""
    vendors, people = [], scenario.reviewers
    for n in range(1, plan.runs + 1):
        vendor_id = f"V{n:04d}"
        rng = Random(f"{plan.seed}|{vendor_id}")
        luck = rng.random()
        answers: Any = "first ask"
        if luck < people.never:
            answers = "never"
        elif luck < people.never + people.late:
            answers = "escalation"
        vendors.append(
            Vendor(
                id=vendor_id,
                sanctioned=rng.random() < plan.sanctioned,
                answers=answers,
                approved=rng.random() >= people.reject,
                delay=rng.uniform(*people.delay),
                refused=refused(vendor_id),
            )
        )
    return vendors
