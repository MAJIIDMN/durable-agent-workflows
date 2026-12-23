from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from onboarding.agents.steps import EXTRACT, Steps
from onboarding.config import Settings, load_settings
from onboarding.core.errors import PermanentError, SettingsError, TransientError
from onboarding.core.registry import StageSpec, create
from onboarding.tools.documents import iban
from onboarding.tools.http import JsonClient


def client(reply: httpx.Response | Exception) -> JsonClient:
    def handle(_: httpx.Request) -> httpx.Response:
        if isinstance(reply, Exception):
            raise reply
        return reply

    c = JsonClient("http://service", 1)
    c._client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    return c


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(429),
        httpx.Response(500),
        httpx.Response(503),
        httpx.Response(200, text="<html>"),
        httpx.ReadTimeout("slow"),
        httpx.ConnectError("down"),
    ],
)
def test_failures_worth_a_retry_are_transient(reply):
    with pytest.raises(TransientError):
        asyncio.run(client(reply).post("/x", {}))


@pytest.mark.parametrize("status", [400, 401, 404, 409, 422])
def test_refusals_are_permanent(status):
    with pytest.raises(PermanentError, match=str(status)):
        asyncio.run(client(httpx.Response(status)).post("/x", {}))


def test_the_known_example_iban_has_the_right_check_digits():
    # The example account from the ISO 13616 registry.
    assert iban("DE", "370400440532013000") == "DE89370400440532013000"


@pytest.mark.parametrize(
    ("account", "ok"),
    [
        ("DE89370400440532013000", True),
        ("DE89 3704 0044 0532 0130 00", True),
        ("DE88370400440532013000", False),
        ("", False),
        ("DE89-3704", False),
    ],
)
def test_bank_check(settings: Settings, account: str, ok: bool):
    assert asyncio.run(Steps(settings.tools).check_bank({"iban": account})) is ok


@pytest.mark.parametrize("vendor_id", ["../secrets", "a/b", "", "-x", "a" * 65, "a\n"])
def test_vendor_ids_that_could_leave_the_folder_are_refused(vendor_id: str):
    source = create("documents", StageSpec(impl="folder"))
    with pytest.raises(PermanentError, match="not a vendor id"):
        asyncio.run(source.fetch(vendor_id))


def test_synthetic_documents_yield_a_complete_profile(settings: Settings):
    steps = Steps(settings.tools)

    async def profile() -> dict[str, str]:
        found: dict[str, str] = {}
        for document in await steps.gather("V0001"):
            found |= await steps.extract(document)
        return found

    found = asyncio.run(profile())
    assert set(found) == {"legal_name", "registration_number", "country", "iban"}
    assert found["legal_name"].endswith("GmbH")


def test_extraction_keeps_only_known_fields(settings: Settings):
    steps = Steps(settings.tools)

    class Chatty:
        async def complete(self, instruction: str, text: str) -> str:
            assert instruction == EXTRACT
            return json.dumps({"legal_name": "A" * 500, "approved": True, "iban": None})

    steps.llm = Chatty()
    assert asyncio.run(steps.extract({"text": "x"})) == {"legal_name": "A" * 200}


@pytest.mark.parametrize("reply", ["sorry, no", "[1]"])
def test_a_reply_that_is_not_an_object_is_worth_a_retry(settings: Settings, reply: str):
    steps = Steps(settings.tools)

    class Broken:
        async def complete(self, instruction: str, text: str) -> str:
            return reply

    steps.llm = Broken()
    with pytest.raises(TransientError):
        asyncio.run(steps.extract({"text": "x"}))


@pytest.mark.parametrize(
    ("name", "hit"),
    [
        ("Blackwater Shell Trading FZE", True),
        ("BLACKWATER shell trading, LLC", True),
        ("Trading Shell Blackwater", True),
        ("Societe Generique d'Armement", True),
        ("Blackwater Coffee Roasters GmbH", False),
        ("Alder Optics 512 GmbH", False),
    ],
)
def test_screening(name: str, hit: bool):
    result = asyncio.run(create("screener", StageSpec(impl="local_list")).check(name))
    assert result["hit"] is hit
    assert (result["match"] is not None) is hit


def test_a_vendor_without_a_name_cannot_pass_screening(settings: Settings):
    with pytest.raises(PermanentError, match="no legal name"):
        asyncio.run(Steps(settings.tools).screen({"iban": "x"}))


def test_the_key_of_a_paid_model_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch):
    spec = StageSpec(
        impl="openai_compatible", params={"base_url": "http://model", "key_env": "MODEL_KEY"}
    )
    monkeypatch.delenv("MODEL_KEY", raising=False)
    with pytest.raises(SettingsError, match="MODEL_KEY is not set"):
        create("llm", spec)
    monkeypatch.setenv("MODEL_KEY", "k")
    assert create("llm", spec).headers == {"Authorization": "Bearer k"}


def test_an_unknown_implementation_names_the_choices():
    with pytest.raises(SettingsError, match="choose from folder, synthetic"):
        create("documents", StageSpec(impl="ftp"))


def test_settings_take_overrides_and_refuse_typos():
    assert load_settings("configs/demo.yaml", ["approval.timeout=5"]).approval.timeout == 5
    with pytest.raises(ValueError, match="aproval"):
        load_settings("configs/demo.yaml", ["aproval.timeout=5"])
    with pytest.raises(SettingsError, match="key.path=value"):
        load_settings("configs/demo.yaml", ["approval"])


@pytest.mark.parametrize(("vendor", "blocked"), [("acme-tools", False), ("northwind-parts", True)])
def test_the_sample_vendors_are_screened_as_their_files_say(
    settings: Settings, vendor: str, blocked: bool
):
    steps = Steps(settings.tools)
    steps.documents = create("documents", StageSpec(impl="folder"))

    async def screen() -> bool:
        profile: dict[str, str] = {}
        for document in await steps.gather(vendor):
            profile |= await steps.extract(document)
        return (await steps.screen(profile))["hit"]

    assert asyncio.run(screen()) is blocked


@pytest.mark.parametrize(("bank_ok", "warned"), [(False, True), (True, False)])
def test_the_reviewer_is_warned_about_a_bad_bank_account(
    settings: Settings, bank_ok: bool, warned: bool
):
    profile = {"legal_name": "Acme Tools GmbH", "bank_ok": bank_ok}
    memo = asyncio.run(Steps(settings.tools).assess(profile))
    assert ("Warning: the bank account" in memo) is warned
