from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from onboarding.agents.store import NoSuchRun, Run, Step
from onboarding.ui.app import create_ui


class FakeStore:
    def __init__(self) -> None:
        self.sent: list[tuple[str, bool]] = []
        self.memo = "Acme matches its documents."

    def runs(self, limit: int) -> list[Run]:
        return [self.run("onboard-acme"), self.run("onboard-done")]

    def run(self, run_id: str) -> Run:
        done = run_id == "onboard-done"
        if run_id not in ("onboard-acme", "onboard-done"):
            raise NoSuchRun(f"no run {run_id!r}")
        status, outcome = ("SUCCESS", "onboarded") if done else ("PENDING", None)
        return Run(run_id, run_id[8:], status, outcome, None, "worker-0", 1.0, None)

    def steps(self, run_id: str) -> list[Step]:
        return [
            Step(1, "assess", 1.0, 2.0, self.memo, None),
            Step(2, "ask for approval", 2.0, 3.0, None, None),
        ]

    def decide(self, run_id: str, approved: bool, reviewer: str) -> None:
        self.sent.append((run_id, approved))


@pytest.fixture
def store() -> FakeStore:
    return FakeStore()


@pytest.fixture
def page(store: FakeStore) -> TestClient:
    return TestClient(create_ui(store), base_url="http://127.0.0.1:18080", follow_redirects=False)


def test_the_first_page_shows_only_open_questions_with_buttons(page: TestClient):
    text = page.get("/").text
    assert text.count("needs a decision") == 1
    assert 'action="/runs/onboard-acme/decision"' in text
    assert 'action="/runs/onboard-done/decision"' not in text


@pytest.mark.parametrize(("answer", "approved"), [("approve", True), ("reject", False)])
def test_the_buttons_send_the_decision(
    page: TestClient, store: FakeStore, answer: str, approved: bool
):
    reply = page.post(
        "/runs/onboard-acme/decision",
        data={"answer": answer},
        headers={"Origin": "http://127.0.0.1:18080", "Sec-Fetch-Site": "same-origin"},
    )
    assert (reply.status_code, reply.headers["location"]) == (303, "/runs/onboard-acme")
    assert store.sent == [("onboard-acme", approved)]


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": "http://127.0.0.1:9999"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Sec-Fetch-Site": "same-site"},
    ],
)
def test_another_site_cannot_approve(page: TestClient, store: FakeStore, headers: dict[str, str]):
    reply = page.post("/runs/onboard-acme/decision", data={"answer": "approve"}, headers=headers)
    assert reply.status_code == 403
    assert store.sent == []


def test_a_foreign_host_name_is_refused(page: TestClient):
    assert page.get("/", headers={"Host": "evil.example"}).status_code == 400


def test_model_output_is_escaped(page: TestClient, store: FakeStore):
    store.memo = "<script>alert(1)</script>"
    for path in ("/", "/runs/onboard-acme"):
        reply = page.get(path)
        assert "<script>" not in reply.text
        assert "default-src 'none'" in reply.headers["content-security-policy"]


def test_wrong_requests_get_a_clear_status(page: TestClient, store: FakeStore):
    assert page.get("/runs/nobody").status_code == 404
    assert page.post("/runs/nobody/decision", data={"answer": "approve"}).status_code == 404
    assert page.post("/runs/onboard-acme/decision", data={"answer": "maybe"}).status_code == 422
    assert page.post("/runs/onboard-done/decision", data={"answer": "approve"}).status_code == 409
    assert store.sent == []
