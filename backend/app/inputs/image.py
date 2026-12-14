"""PNG / JPG / WEBP -> a single Section whose visual is the image itself (text/caption arrives in Phase 2)."""
from pathlib import Path

from PIL import Image, ImageOps

from ..errors import PipelineError
from ..models import Section
from .base import Report, noop_report

Image.MAX_IMAGE_PIXELS = 50_000_000    # decompression-bomb guard


def load(src: Path | str, work: Path, report: Report = noop_report) -> list[Section]:
    report("parsing", 20)
    out_dir = work / "images"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "image.png"
    try:
        with Image.open(src) as im:
            im = ImageOps.exif_transpose(im).convert("RGBA")
            bg = Image.new("RGB", im.size, "white")        # flatten transparency onto white
            bg.paste(im, mask=im.split()[3])
            bg.thumbnail((1920, 1920))
            bg.save(out, "PNG")
    except Exception:
        raise PipelineError("Could not read this image. It may be corrupt.")
    return [Section(index=1, title="", body="", image=out)]
