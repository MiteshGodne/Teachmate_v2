from pathlib import Path
from ..config import settings
from ..errors import PipelineError
from ..models import Section
from ..utils.ppt_converter import convert_with_soffice
from ..utils.ppt_parser import extract_pdf_content
from ..utils.text_split import split_markdown, split_paragraph_text
from .base import Report, noop_report

TEXT_EXTS = {".txt", ".md"}

def _read_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def _docx_headed_markdown(path: Path) -> str | None:
    """Word 'Title'/'Heading N' paragraphs become lines. Returns None if the file has no headings."""
    try:
        from docx import Document
        doc = Document(str(path))
    except Exception:
        return None
    out, headings = [], 0
    for p in doc.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        style = (p.style.name if p.style is not None else "") or ""
        if style.lower().startswith(("heading", "title")):
            out.append(f"\n# {t}\n")
            headings += 1
        else:
            out.append(t + "\n")
    return "\n".join(out) if headings >= 2 else None


def load(src: Path | str, work: Path, report: Report = noop_report) -> list[Section]:
    src = Path(src)
    ext = src.suffix.lower()

    pairs: list[tuple[str, str]] | None = None
    if ext == ".md":
        report("parsing", 20)
        pairs = split_markdown(_read_text(src), "Notes")
    elif ext == ".txt":
        report("parsing", 20)
        chunks = split_paragraph_text(_read_text(src))
        pairs = [(f"Part {i}", c) for i, c in enumerate(chunks, 1)]
    elif ext == ".docx":
        report("parsing", 20)
        md = _docx_headed_markdown(src)
        if md:
            pairs = split_markdown(md, "Notes")          # one section group per heading, never merged across them

    if pairs is None:                                  # .doc .odt .rtf, or a .docx without headings: LibreOffice -> PDF -> text
        report("converting", 12)
        pdf = convert_with_soffice(src, "pdf", work / "pdf")
        report("parsing", 22)
        pages = extract_pdf_content(pdf)
        text = "\n\n".join(p["body"] for p in pages if p["body"])
        chunks = split_paragraph_text(text)
        pairs = [(f"Part {i}", c) for i, c in enumerate(chunks, 1)]

    pairs = [(t, b) for t, b in pairs if b.strip()]
    if not pairs:
        raise PipelineError("No readable text was found in this document.")
    if len(pairs) > settings.max_slides:
        raise PipelineError(f"This document is too long ({len(pairs)} sections). "
                            f"The limit is {settings.max_slides}. Try splitting it.")
    return [Section(index=n, title=t, body=b) for n, (t, b) in enumerate(pairs, 1)]

"""DOCX / DOC / ODT / RTF / TXT / MD -> Sections of ~700 characters, shown as text cards."""