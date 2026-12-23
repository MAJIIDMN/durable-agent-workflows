"""Language models behind one method."""

from __future__ import annotations

import os

from onboarding.core.errors import TransientError
from onboarding.core.registry import register
from onboarding.tools.fake_model import answer
from onboarding.tools.http import JsonClient


@register("llm", "openai_compatible")
class OpenAICompatible:
    """Any server with POST /chat/completions. The fake model server speaks it too."""

    def __init__(
        self, base_url: str, model: str = "fake-1", timeout: float = 30, key_env: str | None = None
    ) -> None:
        self.http = JsonClient(base_url, timeout)
        self.model = model
        self.headers: dict[str, str] = {}
        if key_env:
            if not os.environ.get(key_env):
                raise ValueError(f"the environment variable {key_env} is not set")
            self.headers["Authorization"] = f"Bearer {os.environ[key_env]}"

    async def complete(self, instruction: str, text: str) -> str:
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": instruction},
                {"role": "user", "content": text},
            ],
        }
        reply = await self.http.post("/chat/completions", body, self.headers)
        try:
            return str(reply["choices"][0]["message"]["content"])
        except (KeyError, IndexError, TypeError) as e:
            raise TransientError("the model's reply has no message") from e


@register("llm", "in_process")
class InProcess:
    """The fake model without a server, for tests."""

    async def complete(self, instruction: str, text: str) -> str:
        return answer(instruction, text)
