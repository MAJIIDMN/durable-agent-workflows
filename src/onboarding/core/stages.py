"""What each swappable part of the agent must do.

Every value that crosses these methods is plain JSON, because the durable agent stores it.
Methods raise `TransientError` when a retry may help and `PermanentError` when it cannot.
"""

from __future__ import annotations

from typing import Any, Protocol

Json = dict[str, Any]


class DocumentSource(Protocol):
    async def fetch(self, vendor_id: str) -> list[Json]:
        """The vendor's documents as `{"name": ..., "text": ...}`, always in the same order."""


class LanguageModel(Protocol):
    async def complete(self, instruction: str, text: str) -> str:
        """The model's answer. `instruction` is trusted, `text` is not."""


class Screener(Protocol):
    async def check(self, name: str) -> Json:
        """`{"hit": bool, "match": str | None, "score": float}` for one legal name."""


class RecordService(Protocol):
    async def create(self, payload: Json, key: str | None) -> str:
        """Create a record and return its id. The same key never creates a second record."""

    async def void(self, *, key: str | None = None, record_id: str | None = None) -> None:
        """Undo a create. Safe to repeat, and safe when the create never arrived."""


class ReviewDesk(Protocol):
    async def ask(self, run_id: str, kind: str, memo: str) -> None:
        """Put a request (`approval` or `escalation`) in front of a person."""
