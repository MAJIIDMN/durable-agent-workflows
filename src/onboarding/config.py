"""Settings, loaded from YAML. Relative paths resolve against the working directory."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from onboarding.core.errors import SettingsError
from onboarding.core.registry import StageSpec


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Retry(Strict):
    """Backoff for transient errors. Both agents use the same numbers."""

    attempts: int = Field(5, ge=1)
    first_wait: float = Field(0.5, gt=0, description="Seconds before the second attempt.")
    factor: float = Field(2.0, ge=1)
    max_wait: float = Field(30.0, gt=0)


class Approval(Strict):
    timeout: float = Field(86_400, gt=0, description="Seconds until the request is escalated.")
    escalation_timeout: float = Field(86_400, gt=0, description="Seconds until the run expires.")


class Tools(Strict):
    documents: StageSpec
    llm: StageSpec
    screener: StageSpec
    crm: StageSpec
    erp: StageSpec
    desk: StageSpec


class Engine(Strict):
    """The DBOS system database and how workers share it."""

    database: Path = Path("runs/engine.sqlite")
    synchronous: Literal["normal", "full"] = Field(
        "full", description="normal: a power cut can lose the last commits, a crash cannot."
    )
    concurrency: int = Field(50, ge=1, description="Runs one worker holds, waiting ones included.")
    threads: int = Field(
        8, ge=1, description="Threads for database work in one worker. Waiting runs need none."
    )
    poll: float = Field(1.0, gt=0, description="Seconds between looks for new runs and decisions.")


class Settings(Strict):
    release: int = Field(2, ge=1, le=2, description="Agent logic. 2 adds the bank account check.")
    tools: Tools
    retry: Retry = Retry()
    approval: Approval = Approval()
    engine: Engine = Engine()


def merge(base: dict[str, Any], top: dict[str, Any]) -> dict[str, Any]:
    """`top` wins. A null in `top` removes the key."""
    merged = dict(base)
    for key, value in top.items():
        both = isinstance(value, dict) and isinstance(merged.get(key), dict)
        merged[key] = merge(merged[key], value) if both else value
        if value is None:
            del merged[key]
    return merged


def read_yaml(path: str | Path) -> dict[str, Any]:
    return yaml.safe_load(Path(path).read_text()) or {}


def override(data: dict[str, Any], texts: list[str] | None) -> dict[str, Any]:
    """Apply `key.path=value` overrides. Values are parsed as YAML."""
    for text in texts or []:
        key, sep, value = text.partition("=")
        if not sep or not key:
            raise SettingsError(f"override {text!r} is not key.path=value")
        nested: Any = yaml.safe_load(value)
        for part in reversed(key.split(".")):
            nested = {part: nested}
        data = merge(data, nested)
    return data


def load_settings(path: str | Path, overrides: list[str] | None = None) -> Settings:
    return Settings.model_validate(override(read_yaml(path), overrides))
