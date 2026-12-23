"""Command line entry point: `durable-agent --help`."""

from __future__ import annotations

import asyncio
import signal
from datetime import datetime
from pathlib import Path
from typing import Any

import typer
import typer.core
from pydantic import ValidationError

from onboarding.config import Settings, load_settings
from onboarding.core.errors import PermanentError, SettingsError, TransientError

# Mistakes the user can fix and services that do not answer: shown as one line. Anything else
# keeps its traceback.
EXPECTED = (
    *(FileNotFoundError, LookupError, PermanentError, SettingsError),
    *(TransientError, ValidationError),
)


class _Commands(typer.core.TyperGroup):
    def invoke(self, ctx: Any) -> Any:
        try:
            return super().invoke(ctx)
        except EXPECTED as e:
            typer.echo(f"error: {e}", err=True)
            raise typer.Exit(2) from e


app = typer.Typer(cls=_Commands, no_args_is_help=True, add_completion=False, help=__doc__)
CONFIG = typer.Option(Path("configs/demo.yaml"), "--config", "-c", help="Settings to use.")
OVERRIDE = typer.Option(None, "--set", "-o", help="Override a setting: key.path=value.")


def _store(config: Path, override: list[str] | None = None) -> Any:
    from onboarding.agents.store import RunStore

    return RunStore(load_settings(config, override).engine)


@app.command()
def demo(
    config: Path = CONFIG,
    override: list[str] = OVERRIDE,
    port: int = typer.Option(18080, help="Port of the web page. Services use the next four."),
) -> None:
    """Run mock services, one worker and the web page. A killed worker is replaced."""
    asyncio.run(_demo(load_settings(config, override), port))


async def _demo(settings: Settings, port: int) -> None:
    from onboarding.demo import run_demo

    stop = asyncio.Event()
    for name in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(name, stop.set)
    await run_demo(settings, port, stop, typer.echo)


@app.command()
def worker(
    config: Path = CONFIG,
    override: list[str] = OVERRIDE,
    name: str = typer.Option("worker-0", help="Keep it across restarts to pick up old runs."),
) -> None:
    """Run one durable worker until Ctrl+C."""
    from onboarding.agents import durable

    durable.launch(load_settings(config, override), name, lambda run: typer.echo(f"running {run}"))
    typer.echo(f"{name} is ready")
    try:
        signal.pause()
    except KeyboardInterrupt:
        durable.stop()


@app.command()
def start(vendor_id: str, config: Path = CONFIG) -> None:
    """Queue a run for a vendor and print its id."""
    typer.echo(_store(config).start(vendor_id))


@app.command("list")
def list_runs(config: Path = CONFIG, limit: int = typer.Option(20, min=1)) -> None:
    """Show the newest runs."""
    for run in _store(config).runs(limit):
        typer.echo(f"{run.id:30} {run.status:10} {run.outcome or run.error or ''}")


@app.command()
def show(run_id: str, config: Path = CONFIG) -> None:
    """Show a run and every step it stored."""
    store = _store(config)
    run = store.run(run_id)
    typer.echo(f"{run.id}: {run.status} {run.outcome or run.error or ''}")
    for s in store.steps(run_id):
        at = datetime.fromtimestamp(s.ended).strftime("%H:%M:%S") if s.ended else "--:--:--"
        text = f"error: {s.error}" if s.error else str(s.output if s.output is not None else "")
        typer.echo(f"{s.number:3} {at} {s.name:26} {text[:90]}")


@app.command()
def decide(
    run_id: str,
    approve: bool = typer.Option(..., "--approve/--reject"),
    reviewer: str = typer.Option("cli", help="Stored with the decision."),
    config: Path = CONFIG,
) -> None:
    """Send the reviewer's decision to a run."""
    _store(config).decide(run_id, approve, reviewer)
    typer.echo("sent")


@app.command()
def cancel(run_id: str, config: Path = CONFIG) -> None:
    """Stop a run before its next step. Records it created stay."""
    _store(config).cancel(run_id)
    typer.echo("cancelled")


@app.command()
def retry(run_id: str, config: Path = CONFIG) -> None:
    """Continue a failed or cancelled run from the step that failed."""
    typer.echo(f"continues at step {_store(config).retry(run_id)}")


@app.command()
def void(run_id: str, config: Path = CONFIG) -> None:
    """Undo a run's CRM and ERP records by hand. Safe to repeat."""
    from onboarding.agents.steps import Steps

    _store(config).run(run_id)
    steps = Steps(load_settings(config).tools)

    async def undo() -> None:
        for service in ("erp", "crm"):
            await steps.void(service, f"{run_id}:{service}")
            typer.echo(f"voided {run_id}:{service}")

    asyncio.run(undo())


@app.command()
def chaos(
    config: Path = typer.Option(Path("configs/chaos.yaml"), "--config", "-c"),
    override: list[str] = OVERRIDE,
    system: list[str] = typer.Option(None, help="Only this system. Repeat for more."),
    scenario: list[str] = typer.Option(None, help="Only this scenario. Repeat for more."),
    out: Path = typer.Option(Path("runs/chaos"), help="Folder for chaos.json and chaos.md."),
    resume: bool = typer.Option(False, help="Keep rows that --out already has for these settings."),
) -> None:
    """Run every system through every scenario and write a report."""
    from onboarding.chaos import report
    from onboarding.chaos.experiment import run_experiment
    from onboarding.chaos.plan import load_plan

    plan = load_plan(config, override).pick(system, scenario)
    earlier = report.measured(plan, out) if resume else {}
    results: dict[str, dict[str, Any]] = {}
    broken, path = [], out
    for name, sc in plan.scenarios.items():
        results[name] = {}
        for key, sy in plan.systems.items():
            r = earlier.get(name, {}).get(key) or asyncio.run(run_experiment(plan, sy, sc))
            results[name][key] = r
            path = report.write(plan, results, out)
            if r is None:
                typer.echo(f"{name:16} {key:10} not measured, the machine froze")
                broken.append(f"{name}/{key}")
                continue
            typer.echo(
                f"{name:16} {key:10} {r['completed']:4}/{r['runs']} completed, "
                f"{r['duplicates']} duplicates, {r['tokens_wasted']} tokens wasted, {r['seconds']} s"
            )
            if sy.kind == "durable" and (r["completed"] < r["runs"] or r["duplicates"]):
                broken.append(f"{name}/{key}")
    typer.echo(f"wrote {path}")
    if broken:
        typer.echo(f"error: no result or a failed durable agent in {', '.join(broken)}", err=True)
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
