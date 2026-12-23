"""Where vendor documents come from."""

from __future__ import annotations

import re
from pathlib import Path
from random import Random

from onboarding.core.errors import PermanentError
from onboarding.core.registry import register
from onboarding.core.stages import Json

_VENDOR_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}")


def check_vendor_id(vendor_id: str) -> str:
    """Vendor ids become file names, keys and workflow ids, so only a plain slug is accepted."""
    if not _VENDOR_ID.fullmatch(vendor_id):
        raise PermanentError(f"{vendor_id!r} is not a vendor id (letters, digits and dashes)")
    return vendor_id


@register("documents", "folder")
class FolderDocuments:
    """Reads every .txt file in `path/<vendor id>/`."""

    def __init__(self, path: str = "samples") -> None:
        self.root = Path(path)

    async def fetch(self, vendor_id: str) -> list[Json]:
        folder = self.root / check_vendor_id(vendor_id)
        files = sorted(folder.glob("*.txt"))
        if not files:
            raise PermanentError(f"no documents in {folder}")
        return [{"name": f.stem, "text": f.read_text()} for f in files]


_FIRST = ("Alder", "Birch", "Cobalt", "Delta", "Ember", "Fjord", "Garnet", "Harbor", "Indigo")
_SECOND = ("Castings", "Components", "Freight", "Instruments", "Logistics", "Optics", "Tooling")
_CLAUSE = (
    "The undersigned confirms that the particulars above match the public register on the date "
    "of issue and will be corrected in writing within thirty days of any change. "
)


def iban(country: str, account: str) -> str:
    """An account number with valid ISO 13616 check digits."""
    digits = "".join(str(int(c, 36)) for c in f"{account}{country}00")
    return f"{country}{98 - int(digits) % 97:02d}{account}"


@register("documents", "synthetic")
class SyntheticDocuments:
    """Invents a registration certificate and a bank letter from the vendor id."""

    def __init__(self, sanctioned: list[str] | None = None) -> None:
        self.sanctioned = sanctioned or []

    async def fetch(self, vendor_id: str) -> list[Json]:
        rng = Random(check_vendor_id(vendor_id))
        name = f"{rng.choice(_FIRST)} {rng.choice(_SECOND)} {rng.randint(100, 999)} GmbH"
        if vendor_id in self.sanctioned:
            name = "Blackwater Shell Trading FZE"
        registration = (
            f"CERTIFICATE OF REGISTRATION\nVendor reference: {vendor_id}\nLegal name: {name}\n"
            f"Registration number: HRB {rng.randint(10_000, 99_999)}\nCountry: DE\n\n{_CLAUSE * 4}"
        )
        account = "".join(str(rng.randint(0, 9)) for _ in range(18))
        bank = (
            f"BANK CONFIRMATION LETTER\nVendor reference: {vendor_id}\nAccount holder: {name}\n"
            f"IBAN: {iban('DE', account)}\n\n{_CLAUSE * 3}"
        )
        return [
            {"name": "bank-letter", "text": bank},
            {"name": "registration", "text": registration},
        ]
