"""Maps (stage, name) to a class, so a YAML file can choose implementations."""

from __future__ import annotations

from collections.abc import Callable
from importlib import import_module
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from onboarding.core.errors import SettingsError

_CLASSES: dict[tuple[str, str], type] = {}
# Importing these modules fills the registry.
_BUILTIN = (
    "onboarding.tools.documents",
    "onboarding.tools.llm",
    "onboarding.tools.screening",
    "onboarding.tools.records",
    "onboarding.tools.desk",
)


class StageSpec(BaseModel):
    """`{impl: folder, params: {path: samples}}` in YAML."""

    model_config = ConfigDict(extra="forbid")
    impl: str
    params: dict[str, Any] = Field(default_factory=dict)


def register(stage: str, name: str) -> Callable[[type], type]:
    def add(cls: type) -> type:
        _CLASSES[stage, name] = cls
        return cls

    return add


def create(stage: str, spec: StageSpec) -> Any:
    for module in _BUILTIN:
        import_module(module)
    if (stage, spec.impl) not in _CLASSES:
        known = sorted(name for s, name in _CLASSES if s == stage)
        raise SettingsError(f"unknown {stage} {spec.impl!r}; choose from {', '.join(known)}")
    try:
        return _CLASSES[stage, spec.impl](**spec.params)
    except (TypeError, ValueError) as e:
        raise SettingsError(f"{stage} {spec.impl!r}: {e}") from e
