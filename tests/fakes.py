from __future__ import annotations

from collections.abc import Callable
from typing import Any

from onboarding.core.errors import PermanentError, TransientError


class FakeRecords:
    """A record service in memory. `flaky` creates are stored, but their first reply is lost."""

    def __init__(self, refuse: bool = False, flaky: bool = False, down: bool = False) -> None:
        self.refuse, self.flaky, self.down = refuse, flaky, down
        self.active: dict[str, Any] = {}
        self.created = 0

    async def create(self, payload: dict[str, Any], key: str | None) -> str:
        if self.refuse:
            raise PermanentError("refused")
        record_id = key or f"r{self.created}"
        if record_id not in self.active:
            self.created += 1
            self.active[record_id] = payload
            if self.flaky or self.down:
                raise TransientError("the reply was lost")
        if self.down:
            raise TransientError("still no reply")
        return record_id

    async def void(self, *, key: str | None = None, record_id: str | None = None) -> None:
        self.active.pop(key or record_id or "", None)


class FakeDesk:
    """Answers at once. `answer(kind)` returns None to stay silent."""

    def __init__(
        self,
        answer: Callable[[str], bool | None],
        deliver: Callable[[str, dict[str, Any]], None],
    ) -> None:
        self.answer, self.deliver = answer, deliver
        self.kinds: list[str] = []

    async def ask(self, run_id: str, kind: str, memo: str) -> None:
        self.kinds.append(kind)
        if (approved := self.answer(kind)) is not None:
            self.deliver(run_id, {"approved": approved})
