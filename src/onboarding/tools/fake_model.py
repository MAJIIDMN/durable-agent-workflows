"""What the fake model says. No server code here, so that workers stay small."""

from __future__ import annotations

import json
import re

_FIELDS = {
    "legal_name": r"^(?:Legal name|Account holder): *(.+)$",
    "registration_number": r"^Registration number: *(.+)$",
    "country": r"^Country: *(.+)$",
    "iban": r"^IBAN: *(.+)$",
}


def answer(instruction: str, text: str) -> str:
    """It extracts fields with patterns, or writes one sentence."""
    if "JSON" in instruction:
        found = {k: m[1].strip() for k, p in _FIELDS.items() if (m := re.search(p, text, re.M))}
        return json.dumps(found, sort_keys=True)
    name = re.search(r'"legal_name": *"([^"]+)"', text)
    return f"{name[1] if name else 'The vendor'} matches its documents. No sanctions match found."


def tokens(text: str) -> int:
    """Four characters per token, a common rule of thumb for English."""
    return max(1, len(text) // 4)
