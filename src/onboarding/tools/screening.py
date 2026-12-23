"""Sanctions screening against a local list. No name leaves the machine."""

from __future__ import annotations

import csv
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

from onboarding.core.registry import register
from onboarding.core.stages import Json

# Legal forms say nothing about identity and inflate the similarity of unrelated names.
_LEGAL_FORMS = {
    *("ag", "bv", "co", "corp", "fze", "gmbh", "inc"),
    *("limited", "llc", "ltd", "plc", "pte", "sa", "srl"),
}


def normalise(name: str) -> str:
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    words = "".join(c if c.isalnum() else " " for c in plain).split()
    return " ".join(sorted(w for w in words if w not in _LEGAL_FORMS))


@register("screener", "local_list")
class LocalList:
    """Compares names, ignoring case, accents, word order and legal forms."""

    def __init__(self, path: str = "data/sanctions.csv", threshold: float = 0.88) -> None:
        self.threshold = threshold
        with Path(path).open(newline="") as f:
            self.names = [(row["name"], normalise(row["name"])) for row in csv.DictReader(f)]

    async def check(self, name: str) -> Json:
        wanted = normalise(name)
        score, match = max(
            ((SequenceMatcher(None, wanted, n).ratio(), original) for original, n in self.names),
            default=(0.0, None),
        )
        hit = score >= self.threshold
        return {"hit": hit, "match": match if hit else None, "score": round(score, 3)}
