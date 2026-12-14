"""Turns Sections into narration scripts: AI-written when possible, plain slide text otherwise."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from . import llm
from .config import settings
from .models import Section
from .utils.ppt_parser import pick_script

log = logging.getLogger(__name__)

MAX_CAPTIONS = 15       # vision calls allowed per job (text-less slides / images)
MAX_FAILURES = 3        # after this many LLM failures in one job, stop calling it and use plain text


def will_use_ai(kind: str, script_mode: str) -> bool:
    """AI narration runs for script_mode 'ai', and always for a lone image (it has no other text)."""
    return (script_mode == "ai" or kind == "image") and llm.enabled()


def _limit(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars]
    end = max(cut.rfind(c) for c in ".!?।")
    return (cut[:end + 1] if end > max_chars * 0.5 else cut).strip()


def _short(s: Section, n: int = 400) -> str:
    return f"{s.title} {s.body or s.notes}".strip()[:n]


def build_scripts(sections: list[Section], kind: str, language: str, style: str, script_mode: str, report):
    """Returns (scripts, meta). meta[i] = {"index", "title", "script", "source": ai|fallback|text|empty}."""
    legacy_mode = (script_mode if script_mode in ("auto", "notes", "slide") else "auto") if kind == "slides" else "slide"
    wanted_ai = script_mode == "ai" or kind == "image"
    use_ai = wanted_ai and llm.enabled()
    if wanted_ai and not use_ai:
        log.warning("AI narration wanted but no LLM is configured; using plain text")

    limit = settings.max_script_chars

    def legacy(s: Section) -> str:
        return "" if kind == "image" else pick_script({"notes": s.notes, "body": s.body}, legacy_mode)

    if not use_ai:
        scripts = [_limit(legacy(s), limit) for s in sections]
        meta = [{"index": s.index, "title": s.title, "script": sc, "source": "text" if sc else "empty"}
                for s, sc in zip(sections, scripts)]
        return scripts, meta

    n = len(sections)
    originals = {s.index: _short(s) for s in sections}
    outline = "Outline of the whole input:\n" + "\n".join(
        f"{s.index}. {(s.title or s.body or s.notes)[:50].strip().replace(chr(10), ' ')}" for s in sections)[:1500]
    lock = threading.Lock()
    state = {"failures": 0, "captions": 0}

    def context_for(i: int) -> list[str]:
        if n == 1:
            return ["This is a single standalone item. Give a short self-contained explanation."]
        if i == 0:
            pos = "Open with a one-sentence introduction of the topic, then cover this section."
        elif i == n - 1:
            pos = "This is the last section: continue naturally and finish with a brief wrap-up."
        else:
            pos = "Continue naturally from the previous section. No greeting, no re-introduction."
        ctx = [f"You are narrating section {i + 1} of {n}. {pos}", outline]
        if i > 0:
            ctx.append("Previous section (already narrated): " + originals[sections[i - 1].index])
        if i + 1 < n:
            ctx.append("Next section (comes after this one): " + originals[sections[i + 1].index])
        return ctx

    def breaker_open() -> bool:
        with lock:
            return state["failures"] >= MAX_FAILURES

    def fail():
        with lock:
            state["failures"] += 1

    def trip():                      # key rejected / no usable model: stop calling the LLM for this job
        with lock:
            state["failures"] = MAX_FAILURES

    def one(i: int):
        s = sections[i]
        # Text-less slide or a lone image: let the vision model describe it first
        if not (s.body.strip() or s.notes.strip()) and s.image is not None and not breaker_open():
            with lock:
                allowed = state["captions"] < MAX_CAPTIONS
                state["captions"] += 1
            if allowed:
                try:
                    s.body = llm.describe_image(s.image)
                except llm.LLMUnavailable:
                    trip()
                except Exception as e:
                    log.warning("section %d: image description failed: %s", s.index, e)
                    fail()
        if not (s.body.strip() or s.notes.strip()):
            return i, "", "empty"
        if not breaker_open():
            try:
                return i, llm.write_narration(s, context_for(i), language, style), "ai"
            except llm.LLMUnavailable as e:
                log.warning("LLM unavailable: %s", e)
                trip()
            except Exception as e:
                log.warning("section %d: AI narration failed: %s", s.index, e)
                fail()
        text = legacy(s)
        return i, text, ("fallback" if text.strip() else "empty")

    scripts = [""] * n
    sources = ["empty"] * n
    with ThreadPoolExecutor(max_workers=max(settings.llm_workers, 1)) as pool:
        futures = [pool.submit(one, i) for i in range(n)]
        try:
            for done, fut in enumerate(as_completed(futures), 1):
                i, text, src = fut.result()
                scripts[i], sources[i] = _limit(text, limit), src
                report("scripting", 36 + 14 * done / n)         
        except BaseException:
            for f in futures:
                f.cancel()
            raise

    meta = [{"index": s.index, "title": s.title, "script": sc, "source": src}
            for s, sc, src in zip(sections, scripts, sources)]
    log.info("scripting done: %d ai, %d fallback, %d failures",
             sources.count("ai"), sources.count("fallback"), state["failures"])
    return scripts, meta