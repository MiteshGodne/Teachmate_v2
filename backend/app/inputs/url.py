"""Web page URL -> Sections (split by headings), shown as text cards."""
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
import trafilatura

from ..config import settings
from ..errors import PipelineError
from ..models import Section
from ..utils.text_split import split_markdown
from ..utils.url_safety import assert_public_url
from .base import Report, noop_report

MAX_BYTES = 5 * 1024 * 1024
MAX_REDIRECTS = 3
DEADLINE_SECONDS = 20
HEADERS = {
    "User-Agent": "TeachMate/1.0 (https://github.com/MiteshGodne/teachmate_v2; educational project) httpx",
    "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}
SKIP_TITLES = {"references", "external links", "see also", "notes", "further reading",
               "bibliography", "sources", "citations", "footnotes", "contents", "gallery"}
MAX_URL_SECTIONS = 8     # ~20k characters of narration; lower it (e.g. 15) for quicker demos

def _fetch(url: str) -> str:
    deadline = time.monotonic() + DEADLINE_SECONDS
    current = url
    with httpx.Client(timeout=httpx.Timeout(10.0), follow_redirects=False, headers=HEADERS) as client:
        for _ in range(MAX_REDIRECTS + 1):
            assert_public_url(current)                      # re-check EVERY hop, redirects can point inside
            try:
                with client.stream("GET", current) as r:
                    if r.is_redirect:
                        loc = r.headers.get("location")
                        if not loc:
                            raise PipelineError("That page redirected somewhere invalid.")
                        current = str(httpx.URL(current).join(loc))
                        continue
                    if r.status_code in (401, 403, 429):
                        raise PipelineError("That website blocks automated access. Try another page, or upload the content as a file instead.")
                    if r.status_code >= 400:
                        raise PipelineError(f"The website returned an error ({r.status_code}).")
                    ctype = r.headers.get("content-type", "").lower()
                    if "html" not in ctype and "text" not in ctype:
                        raise PipelineError("That address isn't a web page (try a file upload instead).")
                    buf = bytearray()
                    for chunk in r.iter_bytes():
                        buf += chunk
                        if len(buf) > MAX_BYTES:
                            raise PipelineError("That page is too large.")
                        if time.monotonic() > deadline:
                            raise PipelineError("That website took too long to respond.")
                    try:
                        return bytes(buf).decode(r.encoding or "utf-8", errors="replace")
                    except LookupError:
                        return bytes(buf).decode("utf-8", errors="replace")
            except httpx.HTTPError:
                raise PipelineError("Could not download that page.")
    raise PipelineError("That page redirected too many times.")


def load(src: Path | str, work: Path, report: Report = noop_report) -> list[Section]:
    url = str(src)
    report("parsing", 15)
    html = _fetch(url)
    report("parsing", 22)

    md = trafilatura.extract(html, output_format="markdown", include_comments=False, include_tables=False)
    if not md or len(md.strip()) < 200:
        raise PipelineError("Could not find readable article text on that page "
                            "(it may need JavaScript or a login).")
    meta = trafilatura.extract_metadata(html)
    title = (meta.title if meta and meta.title else urlparse(url).hostname) or "Web page"
    
    pairs = [(t, b) for t, b in split_markdown(md, title)
    if b.strip() and t.lower().replace(" (cont.)", "").strip() not in SKIP_TITLES]
    if not pairs:
        raise PipelineError("Could not find readable article text on that page.")
    pairs = pairs[:MAX_URL_SECTIONS]       # long articles: keep the opening sections instead of failing
        
    return [Section(index=n, title=t, body=b, source=url) for n, (t, b) in enumerate(pairs, 1)]
