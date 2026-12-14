"""PPTX / PPT / PPSX / ODP / PDF -> one Section per (visible) slide or page, with a rendered image."""
from pathlib import Path

from ..config import settings
from ..errors import PipelineError
from ..models import Section
from ..utils.ppt_converter import convert_with_soffice, pdf_to_images
from ..utils.ppt_parser import extract_pdf_content, extract_ppt_content
from .base import Report, noop_report


def _pair_slides_with_images(slides: list[dict], images: list[Path]):
    """LibreOffice may or may not render hidden slides. Handle both."""
    visible = [s for s in slides if not s["hidden"]]
    if len(images) == len(visible):
        return list(zip(images, visible))
    if len(images) == len(slides):
        return [(i, s) for i, s in zip(images, slides) if not s["hidden"]]
    raise PipelineError("Slide rendering didn't match the presentation's slide count.")


def load(src: Path | str, work: Path, report: Report = noop_report) -> list[Section]:
    src = Path(src)
    ext = src.suffix.lower()

    if ext == ".pdf":
        report("parsing", 20)
        slides = extract_pdf_content(src)
        if len(slides) > settings.max_slides:
            raise PipelineError(f"Too many pages ({len(slides)}). The limit is {settings.max_slides}.")
        pdf = src
    else:
        report("converting", 12)
        pptx = src if ext == ".pptx" else convert_with_soffice(src, "pptx", work / "converted")
        report("parsing", 22)
        slides = extract_ppt_content(pptx)
        if not slides:
            raise PipelineError("This presentation has no slides.")
        if len(slides) > settings.max_slides:
            raise PipelineError(f"Too many slides ({len(slides)}). The limit is {settings.max_slides}.")
        report("rendering", 28)
        pdf = convert_with_soffice(pptx, "pdf", work / "pdf")

    report("rendering", 35)
    images = pdf_to_images(pdf, work / "slides")
    pairs = _pair_slides_with_images(slides, images)
    if not pairs:
        raise PipelineError("All slides are hidden, so there is nothing to render.")

    return [
        Section(index=n, title="", body=s["body"], notes=s["notes"], image=img)
        for n, (img, s) in enumerate(pairs, 1)
    ]
