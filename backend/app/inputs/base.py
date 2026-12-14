from pathlib import Path
from typing import Callable, Protocol

from ..models import Section

Report = Callable[[str, float], None]


def noop_report(stage: str, pct: float) -> None:
    pass


class InputAdapter(Protocol):
    """Every input type exposes a function with this shape: raw input in, Sections out."""
    def __call__(self, src: Path | str, work: Path, report: Report = noop_report) -> list[Section]: ...
