from __future__ import annotations

from pathlib import Path

import pytest

from onboarding.config import Approval, Retry, Settings, Tools
from onboarding.core.registry import StageSpec

ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def _in_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


@pytest.fixture
def settings() -> Settings:
    """In-process documents, model and screening. CRM, ERP and desk are replaced by the tests."""
    nowhere = StageSpec(impl="http", params={"base_url": "http://127.0.0.1:9"})
    return Settings(
        tools=Tools(
            documents=StageSpec(impl="synthetic", params={"sanctioned": ["V-BAD"]}),
            llm=StageSpec(impl="in_process"),
            screener=StageSpec(impl="local_list"),
            crm=nowhere,
            erp=nowhere,
            desk=StageSpec(impl="log"),
        ),
        retry=Retry(attempts=3, first_wait=0.001, factor=1, max_wait=0.001),
        approval=Approval(timeout=0.2, escalation_timeout=0.2),
    )
