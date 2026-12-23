"""The mock services decide what the experiment measures, so they get tests of their own."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from onboarding.services.faults import Clock, Dice, LlmFaults, RecordFaults
from onboarding.services.llm import LlmLedger, create_llm
from onboarding.services.records import RecordLedger, create_records

VENDOR = {"vendor_id": "V1", "legal_name": "A"}


def records(**faults: float) -> tuple[TestClient, RecordLedger]:
    ledger = RecordLedger()
    app = create_records("erp", ledger, RecordFaults(hang_for=0, **faults))
    return TestClient(app), ledger


def test_the_same_key_creates_one_record():
    api, ledger = records()
    first = api.post("/records", json=VENDOR, headers={"Idempotency-Key": "k"})
    again = api.post("/records", json=VENDOR, headers={"Idempotency-Key": "k"})
    assert (first.status_code, again.status_code) == (201, 200)
    assert first.json() == again.json()
    assert len(ledger.active("V1")) == 1


def test_without_a_key_every_call_creates_a_record():
    api, ledger = records()
    api.post("/records", json=VENDOR)
    api.post("/records", json=VENDOR)
    assert len(ledger.active("V1")) == 2


def test_a_key_cannot_carry_a_second_payload():
    api, ledger = records()
    api.post("/records", json=VENDOR, headers={"Idempotency-Key": "k"})
    other = api.post(
        "/records", json=VENDOR | {"legal_name": "B"}, headers={"Idempotency-Key": "k"}
    )
    assert other.status_code == 409
    assert len(ledger.records) == 1


def test_voiding_is_repeatable_and_final():
    api, ledger = records()
    api.post("/records", json=VENDOR, headers={"Idempotency-Key": "k"})
    assert api.post("/records/void", json={"key": "k"}).json() == {"voided": 1}
    assert api.post("/records/void", json={"key": "k"}).status_code == 200
    assert ledger.active("V1") == []
    late = api.post("/records", json=VENDOR, headers={"Idempotency-Key": "k"})
    assert late.status_code == 409


def test_a_create_that_arrives_after_its_void_is_refused():
    api, ledger = records()
    assert api.post("/records/void", json={"key": "k"}).json() == {"voided": 0}
    late = api.post("/records", json=VENDOR, headers={"Idempotency-Key": "k"})
    assert late.status_code == 409
    assert ledger.records == []


def test_an_unavailable_service_stores_nothing_and_a_lost_reply_stores_the_record():
    api, ledger = records(unavailable=1)
    assert api.post("/records", json=VENDOR).status_code == 503
    assert ledger.records == []
    api, ledger = records(lost_reply=1)
    api.post("/records", json=VENDOR)
    assert len(ledger.records) == 1


def test_dice_give_each_attempt_its_own_repeatable_number():
    a, b = Dice(1), Dice(1)
    first = [a.roll("x"), a.roll("x")]
    b.roll("other")
    assert [b.roll("x"), b.roll("x")] == first
    assert first[0] != first[1]


def chat(api: TestClient, text: str = "Vendor reference: V1\nLegal name: Acme") -> int:
    messages = [
        {"role": "system", "content": "Reply with JSON"},
        {"role": "user", "content": text},
    ]
    return api.post("/chat/completions", json={"model": "m", "messages": messages}).status_code


def test_every_answer_is_billed_and_errors_are_not():
    ledger = LlmLedger()
    api = TestClient(create_llm(ledger, LlmFaults(latency=0)))
    assert [chat(api), chat(api)] == [200, 200]
    assert [c.vendor_id for c in ledger.charges] == ["V1", "V1"]
    assert len({c.prompt for c in ledger.charges}) == 1

    ledger = LlmLedger()
    api = TestClient(create_llm(ledger, LlmFaults(latency=0, rate_limited=1)))
    assert chat(api) == 429
    assert ledger.charges == []


@pytest.mark.parametrize(("second", "status"), [(1.0, 200), (2.0, 500), (4.9, 500), (5.0, 200)])
def test_an_outage_has_a_start_and_an_end(second: float, status: int):
    class Frozen(Clock):
        def now(self) -> float:
            return second

    faults = LlmFaults(latency=0, outage_at=2, outage_for=3)
    assert chat(TestClient(create_llm(LlmLedger(), faults, clock=Frozen()))) == status
