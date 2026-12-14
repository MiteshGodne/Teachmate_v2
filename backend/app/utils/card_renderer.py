"""Draws a slide-like text card (1280x720) for sections that have no image of their own."""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
MARGIN = 80
BAR = 14
BLUE = (30, 111, 192)
INK = (34, 34, 34)

_REGULAR = ["DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "arial.ttf"]
_BOLD = ["DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "arialbd.ttf"]


def _font(candidates: list[str], size: int):
    for name in candidates:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)     # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font, max_w: int) -> list[str]:
    lines: list[str] = []
    for para in text.split("\n"):
        words = para.split()
        if not words:
            lines.append("")
            continue
        cur = ""
        for w in words:
            trial = f"{cur} {w}".strip()
            if draw.textlength(trial, font=font) <= max_w:
                cur = trial
            else:
                if cur:
                    lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def render_card(title: str, text: str, out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, BAR], fill=BLUE)

    y = MARGIN
    if title.strip():
        tf = _font(_BOLD, 46)
        t_lines = _wrap(d, title.strip(), tf, W - 2 * MARGIN)[:2]
        for ln in t_lines:
            d.text((MARGIN, y), ln, font=tf, fill=BLUE)
            y += 60
        y += 20

    body = text.strip()
    avail_h = H - y - MARGIN
    for size in range(36, 21, -2):                   # shrink until the text fits
        font = _font(_REGULAR, size)
        lines = _wrap(d, body, font, W - 2 * MARGIN)
        line_h = int(size * 1.45)
        if len(lines) * line_h <= avail_h:
            break
    max_lines = max(avail_h // line_h, 1)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip() + " …"
    for ln in lines:
        d.text((MARGIN, y), ln, font=font, fill=INK)
        y += line_h

    img.save(out_path, "PNG")
    return out_path
