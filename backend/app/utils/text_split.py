"""Helpers that turn long text into video-sized pieces."""
import re

MAX_CHARS = 700
HEADING_RE = re.compile(r"^#{1,3}\s+(.+?)\s*#*\s*$")
_SENT_RE = re.compile(r"(?<=[.!?।])\s+")
_ITEM_RE = re.compile(r"^([-*+•]|\d+[.)])\s+")


def _break_long(p: str, max_chars: int) -> list[str]:
    if len(p) <= max_chars:
        return [p]
    out, cur = [], ""
    for s in _SENT_RE.split(p):
        while len(s) > max_chars:                    # one giant sentence: cut at a space
            cut = s.rfind(" ", 0, max_chars)
            cut = cut if cut > 0 else max_chars
            if cur:
                out.append(cur)
                cur = ""
            out.append(s[:cut].strip())
            s = s[cut:].strip()
        if cur and len(cur) + 1 + len(s) > max_chars:
            out.append(cur)
            cur = s
        else:
            cur = f"{cur} {s}".strip()
    if cur:
        out.append(cur)
    return [o for o in out if o]


def split_paragraph_text(text: str, max_chars: int = MAX_CHARS) -> list[str]:
    """Group paragraphs/sentences into chunks of at most max_chars."""
    paras = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n", text)]
    chunks, cur = [], ""
    for p in filter(None, paras):
        for piece in _break_long(p, max_chars):
            if cur and len(cur) + 1 + len(piece) > max_chars:
                chunks.append(cur)
                cur = piece
            else:
                cur = f"{cur} {piece}".strip()
    if cur:
        chunks.append(cur)
    return chunks


def clean_markdown(text: str) -> str:
    """Strip markdown noise so it reads well aloud. List items get a full stop (TTS pause)."""
    out = []
    for line in text.splitlines():
        raw = line.strip()
        if not raw:
            out.append("")
            continue
        is_item = bool(_ITEM_RE.match(raw))
        raw = _ITEM_RE.sub("", raw)
        raw = re.sub(r"^>\s?", "", raw)
        raw = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", raw)
        raw = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", raw)
        raw = re.sub(r"\\?</?[a-zA-Z][^>]*?/?\\?>", "", raw)                  # <sup>, <sub>, <br/>, even backslash-escaped
        raw = re.sub(r"\\([<>\[\]_*])", r"\1", raw)                           # leftover markdown escapes
        raw = re.sub(r"\[\s*(\d+|[a-z]|citation needed|note \d+)\s*\]", "", raw, flags=re.I)   # [1] [a] footnotes
        raw = re.sub(r"(\*\*|__|`)", "", raw)
        raw = re.sub(r"\s+([.,;:!?])", r"\1", raw).strip()                    # no gap left before punctuation
        if not raw:
            continue
        if is_item and raw[-1] not in ".!?:;,।":
            raw += "."
        out.append(raw)
    return "\n".join(out)


def split_markdown(text: str, fallback_title: str, max_chars: int = MAX_CHARS) -> list[tuple[str, str]]:
    """Split on # / ## / ### headings. Returns [(title, body_chunk), ...]; long sections are cut further."""
    blocks: list[tuple[str, list[str]]] = []
    title, buf = fallback_title, []
    for line in text.splitlines():
        m = HEADING_RE.match(line.strip())
        if m:
            blocks.append((title, buf))
            title, buf = m.group(1).strip(), []
        else:
            buf.append(line)
    blocks.append((title, buf))

    out: list[tuple[str, str]] = []
    for t, lines in blocks:
        chunks = split_paragraph_text(clean_markdown("\n".join(lines)), max_chars)
        for i, c in enumerate(chunks):
            out.append((t if i == 0 else f"{t} (cont.)", c))
    return out
