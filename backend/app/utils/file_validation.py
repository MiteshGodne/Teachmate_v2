import os
import zipfile
from pathlib import Path

from ..config import settings
from ..errors import PipelineError

# extension -> input kind (decides which adapter handles the file)
KIND_BY_EXT = {
    ".pptx": "slides", ".ppt": "slides", ".ppsx": "slides", ".odp": "slides", ".pdf": "slides",
    ".docx": "document", ".doc": "document", ".odt": "document", ".rtf": "document",
    ".txt": "document", ".md": "document",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image",
}
ALLOWED_EXTENSIONS = set(KIND_BY_EXT)

OLE_MAGIC = b"\xD0\xCF\x11\xE0"   # legacy .ppt/.doc AND encrypted .pptx/.docx
ZIP_MAGIC = b"PK\x03\x04"
ZIP_EXTS = {".pptx", ".ppsx", ".odp", ".docx", ".odt"}
MAX_TEXT_BYTES = 5 * 1024 * 1024


def validate_upload(path: Path, ext: str) -> None:
    with open(path, "rb") as f:
        head = f.read(16)
    if not head:
        raise PipelineError("The uploaded file is empty.")

    if ext == ".pdf":
        if not head.startswith(b"%PDF"):
            raise PipelineError("This file is not a valid PDF.")
        return

    if ext in (".ppt", ".doc"):
        if not head.startswith(OLE_MAGIC):
            raise PipelineError(f"This file is not a valid {ext} file.")
        return

    if ext == ".rtf":
        if not head.startswith(b"{\\rtf"):
            raise PipelineError("This file is not a valid RTF document.")
        return

    if ext in (".txt", ".md"):
        if os.path.getsize(path) > MAX_TEXT_BYTES:
            raise PipelineError("This text file is too large (limit 5 MB).")
        with open(path, "rb") as f:
            if b"\x00" in f.read(4096):
                raise PipelineError("This doesn't look like a plain-text file.")
        return

    if ext == ".png":
        if not head.startswith(b"\x89PNG\r\n\x1a\n"):
            raise PipelineError("This file is not a valid PNG image.")
        return
    if ext in (".jpg", ".jpeg"):
        if not head.startswith(b"\xFF\xD8\xFF"):
            raise PipelineError("This file is not a valid JPEG image.")
        return
    if ext == ".webp":
        if not (head[:4] == b"RIFF" and head[8:12] == b"WEBP"):
            raise PipelineError("This file is not a valid WebP image.")
        return

    # .pptx / .ppsx / .odp / .docx / .odt are ZIP containers
    if ext not in ZIP_EXTS:
        raise PipelineError("Unsupported file type.")
    if head.startswith(OLE_MAGIC):
        raise PipelineError("This file looks password-protected. Remove the password and try again.")
    if not head.startswith(ZIP_MAGIC):
        raise PipelineError("This file is not valid (corrupt or wrong extension).")

    try:
        with zipfile.ZipFile(path) as zf:
            infos = zf.infolist()
            if len(infos) > 10_000:
                raise PipelineError("The file contains too many internal files.")
            if sum(i.file_size for i in infos) > settings.max_unzipped_mb * 1024 * 1024:
                raise PipelineError("The file is too large once unpacked.")
    except zipfile.BadZipFile:
        raise PipelineError("The file is corrupt.")
