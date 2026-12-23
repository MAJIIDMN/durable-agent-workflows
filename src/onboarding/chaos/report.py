"""Writes the measurements as JSON and as the Markdown tables the README quotes."""

from __future__ import annotations

import io
import json
import os
import platform
import tokenize
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from onboarding.agents import database, durable, plain, store
from onboarding.chaos.plan import Plan

COLUMNS = (
    "Completed",
    "Duplicate records",
    "Orphan records",
    "Asked again",
    "Wasted tokens",
    "Recovery p50 / max",
    "Run time p50 / p95",
)


def code_lines(module: Any) -> int:
    """Lines that hold code. Blank lines, comments and docstrings do not count."""
    source = Path(module.__file__).read_text()
    skip = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT}
    lines: set[int] = set()
    fresh = True
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        docstring = fresh and token.type == tokenize.STRING
        if token.type not in skip and not docstring and token.type != tokenize.ENDMARKER:
            lines.update(range(token.start[0], token.end[0] + 1))
        if token.type != tokenize.COMMENT:
            fresh = token.type in (tokenize.NEWLINE, tokenize.NL, tokenize.INDENT, tokenize.DEDENT)
    return len(lines)


def sizes() -> dict[str, int]:
    return {
        "plain": code_lines(plain),
        "durable": code_lines(durable),
        "database": code_lines(database),
        "store": code_lines(store),
    }


def environment() -> dict[str, Any]:
    pages = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    return {
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "python": platform.python_version(),
        "dbos": version("dbos"),
        "cpus": os.cpu_count(),
        "memory_mb": pages // 2**20,
        "load": round(os.getloadavg()[0], 1),
    }


def _seconds(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f} s"


def _row(title: str, r: dict[str, Any] | None) -> str:
    if r is None:
        return f"| {title} | not measured, the machine froze |" + " |" * (len(COLUMNS) - 1)
    share = r["tokens_wasted"] / r["tokens_billed"] if r["tokens_billed"] else 0
    recovery = "n/a"
    if r["interrupted"]:
        recovery = f"{_seconds(r['recovery_p50'])} / {_seconds(r['recovery_max'])}"
        if r["resumed"] < r["interrupted"]:
            recovery = f"{r['interrupted'] - r['resumed']} of {r['interrupted']} never resumed"
    cells = (
        title,
        f"{r['completed']}/{r['runs']} ({r['completed'] / r['runs']:.1%})",
        str(r["duplicates"]),
        str(r["orphans"]),
        str(r["asked_again"]),
        f"{r['tokens_wasted']:,} ({share:.1%})",
        recovery,
        f"{_seconds(r['duration_p50'])} / {_seconds(r['duration_p95'])}",
    )
    return "| " + " | ".join(cells) + " |"


def _stalls(plan: Plan, results: dict[str, dict[str, Any]]) -> str:
    rows = [r for by_system in results.values() for r in by_system.values() if r]
    if not rows:
        return "The machine froze in every row, so nothing was measured."
    repeats = sum(r["attempts"] - 1 for r in rows)
    longest = max(r["longest_stall"] for r in rows)
    return (
        f"A row starts over when the machine froze for more than {plan.max_stall:g} s. "
        f"That happened {repeats} times. Longest freeze in a row that counts: {longest:.1f} s."
    )


def markdown(plan: Plan, results: dict[str, dict[str, Any]], env: dict[str, Any]) -> str:
    out = [
        "# Failure injection results",
        "",
        f"{plan.runs} runs per row on {plan.workers} workers, seed {plan.seed}. {env['date']}, Python "
        f"{env['python']}, DBOS {env['dbos']}, {env['cpus']} CPUs, {env['memory_mb']} MB of memory, "
        f"load average {env['load']}.",
        "",
        f"Runs start over {plan.arrive_within:g} s. Reviewers answer after "
        "{:g} to {:g} s.".format(*next(iter(plan.scenarios.values())).reviewers.delay),
        "",
        _stalls(plan, results),
    ]
    for name, by_system in results.items():
        out += ["", f"## {plan.scenarios[name].title}", ""]
        out += ["| System | " + " | ".join(COLUMNS) + " |", "|---" * (len(COLUMNS) + 1) + "|"]
        out += [_row(plan.systems[s].title, r) for s, r in by_system.items()]
    lines = sizes()
    out += [
        "",
        "## Code size",
        "",
        "| Part | Lines of code |",
        "|---|---|",
        f"| Plain agent | {lines['plain']} |",
        f"| Durable agent | {lines['durable']} |",
        f"| SQLite setup for the engine | {lines['database']} |",
        f"| Start, inspect, decide and retry from outside | {lines['store']} |",
        "",
    ]
    return "\n".join(out)


def measured(plan: Plan, folder: Path) -> dict[str, dict[str, Any]]:
    """Rows of an earlier, interrupted run that used the same settings and engine."""
    path = folder / "chaos.json"
    if not path.is_file():
        return {}
    old = json.loads(path.read_text())
    same = ("systems", "scenarios")
    now = plan.model_dump(mode="json")
    if {k: v for k, v in old["plan"].items() if k not in same} != {
        k: v for k, v in now.items() if k not in same
    } or old["environment"]["dbos"] != version("dbos"):
        return {}
    return {
        name: {
            key: row
            for key, row in by_system.items()
            if row
            and now["systems"].get(key) == old["plan"]["systems"][key]
            and now["scenarios"].get(name) == old["plan"]["scenarios"][name]
        }
        for name, by_system in old["results"].items()
    }


def write(plan: Plan, results: dict[str, dict[str, Any]], folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    env = environment()
    data = {
        "environment": env,
        "plan": plan.model_dump(mode="json"),
        "code_lines": sizes(),
        "results": results,
    }
    (folder / "chaos.json").write_text(json.dumps(data, indent=2) + "\n")
    path = folder / "chaos.md"
    path.write_text(markdown(plan, results, env))
    return path
