"""Adapter registry: input kind -> function that returns list[Section]."""
from . import document, image, slides, url
from .base import InputAdapter

_ADAPTERS: dict[str, InputAdapter] = {
    "slides": slides.load,
    "document": document.load,
    "image": image.load,
    "url": url.load,
}


def get_adapter(kind: str) -> InputAdapter:
    try:
        return _ADAPTERS[kind]
    except KeyError:
        raise ValueError(f"Unknown input kind: {kind}")
