from dataclasses import dataclass
from pathlib import Path

LAB = Path(__file__).resolve().parents[2]
ROOT = LAB.parents[1]
FIXTURES = LAB / "fixtures"
OSSIE_COMMIT = "6ebc5e5612467dac405985f44ea078b39c891bee"


@dataclass(frozen=True)
class Case:
    id: str
    metric: str
    groups: tuple[str, ...] = ()
    where: tuple[str, ...] = ()
    # Explicit alias map, not positional renaming of arbitrary compiler output.
    aliases: tuple[tuple[str, str], ...] = ()

