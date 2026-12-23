"""The experiment itself: its vendors, its arithmetic and one small run with real workers."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest

from onboarding.chaos import experiment, report
from onboarding.chaos.experiment import World, measure, run_experiment
from onboarding.chaos.plan import Plan, Vendor, draw_vendors, load_plan
from onboarding.core.errors import SettingsError
from onboarding.fleet.fleets import Progress
from onboarding.services.desk import Ask
from onboarding.services.llm import Charge
from onboarding.services.records import Record


@pytest.fixture(scope="module")
def plan() -> Plan:
    return load_plan(Path(__file__).parent.parent / "configs/chaos.yaml")


def vendor(n: str, **changes: object) -> Vendor:
    fields = dict(
        id=n, sanctioned=False, answers="first ask", approved=True, delay=0.0, refused=False
    )
    return Vendor(**fields | changes)


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({}, "onboarded"),
        ({"sanctioned": True, "refused": True}, "blocked"),
        ({"answers": "never"}, "expired"),
        ({"answers": "escalation"}, "onboarded"),
        ({"approved": False, "refused": True}, "rejected"),
        ({"refused": True}, "compensated"),
    ],
)
def test_what_should_happen_to_a_vendor(changes: dict[str, object], expected: str):
    assert vendor("V1", **changes).expected == expected


def test_vendors_depend_on_the_seed_only(plan: Plan):
    scenario = plan.scenarios["slow_reviewers"]
    first = draw_vendors(plan, scenario, lambda _: False)
    assert first == draw_vendors(plan, scenario, lambda _: False)
    other = plan.model_copy(update={"seed": plan.seed + 1})
    assert first != draw_vendors(other, scenario, lambda _: False)


class Books:
    """Stands in for a fleet that has finished."""

    def __init__(self, runs: dict[str, Progress], interruptions: list[tuple[str, float]]) -> None:
        self.runs, self.interruptions = runs, interruptions


def test_the_arithmetic_on_a_worked_example(plan: Plan):
    world = World(plan, plan.scenarios["calm"])
    by_run = {f"r{n}": vendor(f"V{n}") for n in range(1, 5)}
    runs = {
        # Killed at 5, resumed at 7, and one prompt was billed twice.
        "r1": Progress(0, started=[(1, "a"), (7, "a")], ended=10, outcome="onboarded"),
        # Finished, but the CRM holds two records.
        "r2": Progress(0, started=[(1, "a")], ended=4, outcome="onboarded"),
        # Lost after its CRM record was created.
        "r3": Progress(0, started=[(1, "a")], lost=True),
        # Ended just before the kill, so the kill did not interrupt it.
        "r4": Progress(0, started=[(1, "a")], ended=4.9, outcome="onboarded"),
    }
    for v, crm, erp in (("V1", 1, 1), ("V2", 2, 1), ("V3", 1, 0), ("V4", 1, 1)):
        for books, count in ((world.crm, crm), (world.erp, erp)):
            books.records += [Record(f"{v}{i}", {"vendor_id": v}, None) for i in range(count)]
    world.llm.charges += [
        Charge("V1", "p1", 100),
        Charge("V1", "p1", 100),
        Charge("V2", "p2", 100),
        Charge("V3", "p3", 100),
        Charge("V4", "p4", 100),
    ]
    world.desk.asks += [Ask(run_id=r, kind="approval", memo="") for r in ("r1", "r1", "r2")]

    m = measure(by_run, Books(runs, [("r1", 5), ("r3", 5), ("r4", 5)]), world)  # type: ignore[arg-type]
    assert (m["completed"], m["duplicates"], m["orphans"], m["asked_again"]) == (2, 1, 1, 1)
    assert (m["tokens_billed"], m["tokens_wasted"]) == (500, 300)
    assert (m["interrupted"], m["resumed"], m["recovery_p50"]) == (2, 1, 2)
    assert (m["duration_p50"], m["duration_p95"]) == (4.9, 10)
    assert m["outcomes"] == {"onboarded": 3, "unfinished": 1}


def test_a_typo_in_a_name_lists_the_choices(plan: Plan):
    with pytest.raises(SettingsError, match="unknown 'durabel'; choose from plain"):
        plan.pick(["durabel"], None)


@pytest.mark.parametrize(("freezes", "row"), [(2, {"completed": 1, "attempts": 3}), (99, None)])
def test_a_row_starts_over_when_the_machine_froze(
    plan: Plan, monkeypatch: pytest.MonkeyPatch, freezes: int, row: dict[str, int] | None
):
    left = [experiment.Frozen()] * freezes

    async def once(*_: Any) -> dict[str, int]:
        if left:
            raise left.pop()
        return {"completed": 1}

    monkeypatch.setattr(experiment, "_run_once", once)
    monkeypatch.setattr(experiment, "PAUSE", 0)
    found = asyncio.run(run_experiment(plan, plan.systems["plain"], plan.scenarios["calm"]))
    assert found == row


def test_a_freeze_ends_the_work_at_once():
    async def freeze() -> None:
        await asyncio.sleep(0.1)
        time.sleep(0.4)
        await asyncio.sleep(60)

    with pytest.raises(experiment.Frozen):
        asyncio.run(experiment._watched(freeze(), 0.2))
    assert max(asyncio.run(experiment._watched(asyncio.sleep(0), 5))) < 5


@pytest.fixture(scope="module")
def killed() -> dict[str, dict[str, Any]]:
    """Both workers are killed while every run waits for its reviewer."""
    small = load_plan(
        "configs/chaos.yaml",
        [
            "runs=6",
            "max_stall=20",
            "call_timeout=30",
            "arrive_within=0.2",
            "sanctioned=0",
            "give_up_after=60",
            "restart_after=0.1",
            "scenarios.worker_kill.kill_at=[4, 4]",
            "scenarios.worker_kill.reviewers={delay: [6, 7], reject: 0}",
        ],
    ).pick(["plain", "restarted", "durable"], ["worker_kill"])
    scenario = small.scenarios["worker_kill"]
    return {
        name: asyncio.run(run_experiment(small, system, scenario))
        for name, system in small.systems.items()
    }


def test_killed_workers(killed: dict[str, dict[str, Any]]):
    plain, restarted, durable = (killed[k] for k in ("plain", "restarted", "durable"))
    assert plain["completed"] == 0
    assert plain["resumed"] == 0

    assert restarted["completed"] == 6
    assert restarted["asked_again"] == 6
    assert restarted["tokens_wasted"] > 0

    assert durable["completed"] == 6
    assert durable["interrupted"] == durable["resumed"] == 6
    assert (durable["duplicates"], durable["orphans"], durable["asked_again"]) == (0, 0, 0)
    assert durable["tokens_wasted"] == 0


@pytest.fixture
def rows() -> dict[str, dict[str, Any]]:
    """What three systems might leave behind. The durable one was never measured."""
    row = {
        **dict(runs=6, completed=6, duplicates=0, orphans=0, asked_again=0),
        **dict(tokens_billed=1000, tokens_wasted=250, interrupted=4, resumed=4),
        **dict(recovery_p50=1.24, recovery_max=2, duration_p50=3, duration_p95=4),
        **dict(attempts=1, longest_stall=0.1),
    }
    lost = row | {"completed": 2, "resumed": 0, "recovery_p50": None, "recovery_max": None}
    return {"worker_kill": {"plain": lost, "restarted": row | {"attempts": 3}, "durable": None}}


def test_the_report_holds_the_tables_and_the_raw_numbers(plan: Plan, rows, tmp_path: Path):
    text = report.write(plan, rows, tmp_path).read_text()
    assert "## Workers killed" in text
    assert "| Plain loop | 2/6 (33.3%) |" in text
    assert "4 of 4 never resumed" in text
    assert "250 (25.0%) | 1.2 s / 2.0 s |" in text
    assert "That happened 2 times." in text
    assert "| Durable workflow | not measured, the machine froze |" in text
    data = json.loads((tmp_path / "chaos.json").read_text())
    assert data["results"] == rows
    assert data["plan"]["seed"] == plan.seed


def test_an_interrupted_run_resumes_with_the_rows_it_has(plan: Plan, rows, tmp_path: Path):
    assert report.measured(plan, tmp_path) == {}
    report.write(plan, rows, tmp_path)

    assert report.measured(plan, tmp_path)["worker_kill"].keys() == {"plain", "restarted"}
    other = plan.model_copy(update={"seed": plan.seed + 1})
    assert report.measured(other, tmp_path) == {}
    kills = plan.scenarios["worker_kill"].model_copy(update={"kill_at": [1]})
    other = plan.model_copy(update={"scenarios": plan.scenarios | {"worker_kill": kills}})
    assert report.measured(other, tmp_path) == {"worker_kill": {}}


def test_code_lines_skip_comments_blanks_and_docstrings(tmp_path: Path):
    class Module:
        __file__ = str(tmp_path / "m.py")

    Path(Module.__file__).write_text(
        '"""Doc.\n\nMore."""\n\n# note\nx = 1  # why\n\n\ndef f():\n    """Doc."""\n    return (\n        x\n    )\n'
    )
    assert report.code_lines(Module) == 5
