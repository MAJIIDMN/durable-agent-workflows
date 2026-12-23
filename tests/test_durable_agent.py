"""The workflow on a real engine and a real SQLite file. Stopping the engine stands in for a crash."""

from __future__ import annotations

import tempfile
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from onboarding.agents import durable
from onboarding.agents.store import NoSuchRun, RunStore, waiting_for
from onboarding.cli import app
from onboarding.config import Engine, Settings
from onboarding.core.errors import PermanentError, TransientError
from tests.fakes import FakeDesk, FakeRecords


class Bench:
    """One worker with fakes around it. `calls` counts what the outside world saw."""

    def __init__(self, settings: Settings, folder: Path) -> None:
        engine = Engine(
            database=folder / "engine.sqlite", synchronous="normal", poll=0.02, concurrency=10
        )
        self.settings = settings.model_copy(update={"engine": engine})
        self.crm, self.erp = FakeRecords(), FakeRecords()
        self.answer: Callable[[str], bool | None] = lambda _: True
        self.desk = FakeDesk(lambda kind: self.answer(kind), self._deliver)
        self.calls: Counter[str] = Counter()
        self.model_down = False
        self.running: list[str] = []
        self.up()
        self.store = RunStore(engine)

    def _deliver(self, run_id: str, decision: dict[str, Any]) -> None:
        # From another thread, because a step may not send messages itself.
        args = (run_id, decision["approved"], "test")
        threading.Thread(target=self.store.decide, args=args).start()

    def up(self, release: int = 2) -> None:
        settings = self.settings.model_copy(update={"release": release})
        durable.launch(settings, "worker-0", self.running.append, self._fakes)

    def _fakes(self, steps: Any) -> None:
        steps.services = {"crm": self.crm, "erp": self.erp}
        steps.desk = self.desk
        complete = steps.llm.complete

        async def counted(instruction: str, text: str) -> str:
            self.calls["model"] += 1
            if self.model_down:
                raise TransientError("model down")
            return await complete(instruction, text)

        steps.llm.complete = counted

    def until(self, done: Callable[[], Any], seconds: float = 40) -> Any:
        end = time.time() + seconds
        while time.time() < end:
            if result := done():
                return result
            time.sleep(0.02)
        raise AssertionError("nothing happened in time")

    def finish(self, run_id: str) -> str | None:
        done = ("SUCCESS", "ERROR", "CANCELLED")
        self.until(lambda: self.store.run(run_id).status in done)
        return self.store.run(run_id).outcome

    def waits(self, run_id: str) -> Any:
        return self.until(lambda: waiting_for(self.store.run(run_id), self.store.steps(run_id)))

    def names(self, run_id: str) -> list[str]:
        return [s.name for s in self.store.steps(run_id)]


@pytest.fixture
def bench(settings: Settings) -> Iterator[Bench]:
    memory = Path("/dev/shm")
    with tempfile.TemporaryDirectory(dir=memory if memory.is_dir() else None) as folder:
        b = Bench(settings, Path(folder))
        yield b
        durable.stop()
        b.store.close()


def patient(bench: Bench) -> None:
    """Nobody answers by themselves, and the timers are too long to matter."""
    bench.answer = lambda _: None
    long = bench.settings.approval.model_copy(update={"timeout": 60, "escalation_timeout": 60})
    bench.settings = bench.settings.model_copy(update={"approval": long})
    durable.stop()
    bench.up()


def test_an_approved_vendor_gets_one_record_in_each_service(bench: Bench):
    run_id = bench.store.start("V0001")
    assert bench.store.start("V0001") == run_id
    assert bench.finish(run_id) == "onboarded"
    assert (bench.crm.created, bench.erp.created) == (1, 1)
    assert bench.desk.kinds == ["approval"]


def test_nobody_answers_and_the_run_expires(bench: Bench):
    bench.answer = lambda _: None
    assert bench.finish(bench.store.start("V0001")) == "expired"
    assert bench.desk.kinds == ["approval", "escalation"]
    assert bench.crm.created == 0


def test_a_lost_reply_does_not_create_a_second_record(bench: Bench):
    bench.crm.flaky = bench.erp.flaky = True
    assert bench.finish(bench.store.start("V0001")) == "onboarded"
    assert (bench.crm.created, bench.erp.created) == (1, 1)


@pytest.mark.parametrize("fault", ["refuse", "down"])
def test_when_the_erp_fails_for_good_nothing_is_left_behind(bench: Bench, fault: str):
    setattr(bench.erp, fault, True)
    run_id = bench.store.start("V0001")
    assert bench.finish(run_id) == "compensated"
    assert bench.crm.active == bench.erp.active == {}
    assert bench.names(run_id)[-2:] == ["void erp", "void crm"]


def test_a_new_worker_resumes_without_paying_the_model_or_asking_twice(bench: Bench):
    patient(bench)
    run_id = bench.store.start("V0001")
    bench.waits(run_id)
    calls = bench.calls["model"]
    assert calls == 3

    durable.stop()
    bench.up()
    bench.until(lambda: len(bench.running) == 2)
    bench.store.decide(run_id, True, "test")
    assert bench.finish(run_id) == "onboarded"
    assert bench.calls["model"] == calls
    assert bench.desk.kinds == ["approval"]


def test_a_decision_sent_while_no_worker_runs_is_kept(bench: Bench):
    patient(bench)
    run_id = bench.store.start("V0001")
    bench.waits(run_id)
    durable.stop()
    bench.store.decide(run_id, False, "first")
    bench.store.decide(run_id, True, "second")
    bench.up()
    assert bench.finish(run_id) == "rejected"


def test_a_failed_run_continues_at_the_step_that_failed(bench: Bench):
    bench.model_down = True
    run_id = bench.store.start("V0001")
    assert bench.finish(run_id) is None
    failed = bench.store.steps(run_id)[-1]
    assert (failed.name, failed.error is not None) == ("extract bank-letter", True)

    bench.model_down = False
    assert bench.store.retry(run_id) == failed.number
    assert bench.finish(run_id) == "onboarded"
    with pytest.raises(PermanentError, match="only a failed or cancelled run"):
        bench.store.retry(run_id)


def test_the_command_line_refuses_to_retry_a_finished_run_in_one_line(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
):
    run_id = bench.store.start("V0001")
    assert bench.finish(run_id) == "onboarded"
    monkeypatch.setattr("onboarding.cli._store", lambda config: bench.store)
    result = CliRunner().invoke(app, ["retry", run_id])
    assert result.exit_code == 2
    assert result.output.startswith("error: ")


def test_a_new_release_keeps_the_path_of_runs_already_past_the_change(bench: Bench):
    patient(bench)
    durable.stop()
    bench.up(release=1)
    old = bench.store.start("V0001")
    bench.waits(old)

    durable.stop()
    bench.up(release=2)
    new = bench.store.start("V0002")
    bench.waits(new)
    for run_id in (old, new):
        bench.store.decide(run_id, True, "test")
        assert bench.finish(run_id) == "onboarded"
    assert "check bank" not in bench.names(old)
    assert "check bank" in bench.names(new)


def test_history_is_stored_as_json(bench: Bench):
    run_id = bench.store.start("V0001")
    bench.finish(run_id)
    screen = next(s for s in bench.store.steps(run_id) if s.name == "screen")
    assert screen.output["hit"] is False
    raw = Path(bench.settings.engine.database).read_bytes()
    wal = Path(f"{bench.settings.engine.database}-wal")
    raw += wal.read_bytes() if wal.exists() else b""
    assert b"portable_json" in raw
    assert b"py_pickle" not in raw


def test_an_unknown_run_is_reported(bench: Bench):
    with pytest.raises(NoSuchRun):
        bench.store.decide("onboard-nobody", True, "test")


def test_waiting_runs_hold_no_threads(bench: Bench) -> None:
    durable.stop()
    engine = bench.settings.engine.model_copy(update={"threads": 2})
    bench.settings = bench.settings.model_copy(update={"engine": engine})
    patient(bench)
    bench.up()

    runs = [bench.store.start(f"V{n:04d}") for n in range(8)]
    for run_id in runs:
        bench.waits(run_id)
    pool = [t for t in threading.enumerate() if t.name.startswith("dbos-executor-")]
    for run_id in runs:
        bench.store.decide(run_id, True, "test")

    assert len(pool) <= 2
    assert [bench.finish(run_id) for run_id in runs] == ["onboarded"] * 8
