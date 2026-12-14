from dataclasses import dataclass
from pathlib import Path


@dataclass
class Section:
    """One 'slide' of the final video, whatever the input type was."""
    index: int                  # 1-based position in the video
    title: str                  # shown on generated cards
    body: str                   # main text (slide text / paragraph / page text)
    notes: str = ""             # speaker notes (slides only)
    image: Path | None = None   # visual for this section; None -> pipeline renders a text card
    source: str = ""            # filename or URL this came from
    hidden: bool = False
