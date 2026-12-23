from __future__ import annotations

import asyncio
from typing import Any

import pytest

from onboarding.agents.plain import Inbox, onboard, with_retry
from onboarding.agents.steps import Steps
from onboarding.config import Retry, Settings
from onboarding.core.errors import PermanentError, TransientError
from tests.fakes import FakeDesk, FakeRecords


def run(
    settings: Settings,
    crm: FakeRecords,
    erp: FakeRecords,
    answer: Any,
    vendor: str = "V0001",
    keys: bool = True,
) -> tuple[str, FakeDesk]:
    async def go() -> tuple[str, FakeDesk]:
        steps, inbox = Steps(settings.tools), Inbox()
        steps.services = {"crm": crm, "erp": erp}
        desk = steps.desk = FakeDesk(answer, inbox.deliver)
        return await onboard("run-1", vendor, steps, inbox, settings, keys), desk

    return asyncio.run(go())


def yes(_kind: str) -> bool:
    return True


def test_an_approved_vendor_gets_one_record_in_each_service(settings: Settings):
    crm, erp = FakeRecords(), FakeRecords()
    outcome, desk = run(settings, crm, erp, yes)
    assert outcome == "onboarded"
    assert (len(crm.active), len(erp.active)) == (1, 1)
    assert desk.kinds == ["approval"]


def test_a_sanctioned_vendor_is_blocked_before_anyone_is_asked(settings: Settings):
    crm, erp = FakeRecords(), FakeRecords()
    outcome, desk = run(settings, crm, erp, yes, vendor="V-BAD")
    assert (outcome, desk.kinds, crm.active) == ("blocked", [], {})


def test_a_rejected_vendor_gets_no_records(settings: Settings):
    crm, erp = FakeRecords(), FakeRecords()
    assert run(settings, crm, erp, lambda _: False)[0] == "rejected"
    assert crm.active == erp.active == {}


def test_silence_escalates_once_and_a_late_answer_still_counts(settings: Settings):
    outcome, desk = run(
        settings, FakeRecords(), FakeRecords(), lambda kind: kind == "escalation" or None
    )
    assert (outcome, desk.kinds) == ("onboarded", ["approval", "escalation"])


def test_nobody_answers_and_the_run_expires(settings: Settings):
    outcome, desk = run(settings, FakeRecords(), FakeRecords(), lambda _: None)
    assert (outcome, desk.kinds) == ("expired", ["approval", "escalation"])


@pytest.mark.parametrize("keys", [True, False])
def test_a_refusal_by_the_erp_undoes_the_crm_record(settings: Settings, keys: bool):
    crm = FakeRecords()
    outcome, _ = run(settings, crm, FakeRecords(refuse=True), yes, keys=keys)
    assert outcome == "compensated"
    assert (crm.created, crm.active) == (1, {})


def test_retry_waits_longer_each_time_and_gives_up(monkeypatch: pytest.MonkeyPatch):
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    async def fail() -> None:
        raise TransientError("down")

    monkeypatch.setattr("onboarding.agents.plain.asyncio.sleep", sleep)
    with pytest.raises(TransientError):
        asyncio.run(with_retry(Retry(attempts=5, first_wait=1, factor=3, max_wait=10), fail))
    assert waits == [1, 3, 9, 10]


def test_a_refusal_is_not_retried():
    calls = []

    async def refuse() -> None:
        calls.append(1)
        raise PermanentError("no")

    with pytest.raises(PermanentError):
        asyncio.run(with_retry(Retry(), refuse))
    assert len(calls) == 1
