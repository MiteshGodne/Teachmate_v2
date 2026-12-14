import logging
import shutil
from pathlib import Path

from .config import settings
from .errors import JobCancelled, PipelineError
from .inputs import get_adapter
from .jobs import JobStore
from .models import Section
from .utils.audio_generator import generate_audio_files
from .utils.card_renderer import render_card
from .utils.file_validation import validate_upload
from .utils.ppt_parser import pick_script
from .utils.video_creator import build_video

log = logging.getLogger(__name__)


def _script_for(section: Section, mode: str) -> str:
    return pick_script({"notes": section.notes, "body": section.body}, mode)


def run_pipeline(job_id: str, spec: dict, language: str, script_mode: str, store: JobStore):
    """spec = {"kind": "slides|document|image|url", "ext": ".pptx" (or ""), "url": "..." (or "")}"""
    kind = spec["kind"]
    job_dir = settings.jobs_dir / job_id          # data/jobs/<id>/
    work = job_dir / "work"                       # data/jobs/<id>/work/
    out_dir = job_dir / "out"
    work.mkdir(parents=True, exist_ok=True)

    def report(stage: str, pct: float):
        # Called often, so it doubles as the cancel checkpoint.
        if store.is_cancelled(job_id):
            raise JobCancelled()
        store.update(job_id, stage=stage, progress=int(pct))

    try:
        log.info("job=%s started kind=%s ext=%s lang=%s", job_id, kind, spec.get("ext"), language)
        store.update(job_id, status="running")
        report("validating", 5)

        if kind == "url":
            src: Path | str = spec["url"]
        else:
            src = work / f"source{spec['ext']}"
            validate_upload(src, spec["ext"])

        sections = get_adapter(kind)(src, work, report)
        if not sections:
            raise PipelineError("Nothing to turn into a video.")

        # Sections without their own picture (documents, web pages) get a generated text card
        report("rendering", 36)
        for s in sections:
            if s.image is None:
                s.image = render_card(s.title or s.source, s.body, work / "cards" / f"card_{s.index:04d}.png")

        # Speaker notes only exist for slides, so other kinds always narrate their body text
        mode = script_mode if kind == "slides" else "slide"
        scripts = [_script_for(s, mode)[: settings.max_script_chars].strip() for s in sections]

        # A lone image is allowed to be silent until Phase 2 adds AI image captions
        if not any(scripts) and kind != "image":
            raise PipelineError("No narration text found. Add speaker notes, or use a file with real text "
                                "(scanned or image-only files can't be narrated).")
        if sum(len(s) for s in scripts) > settings.max_total_chars:
            raise PipelineError("This input has too much text for one video. Try splitting it.")

        audios = generate_audio_files(scripts, language, report)
        video, srt, duration = build_video([s.image for s in sections], audios, scripts, work, out_dir, report)

        report("encoding", 95)             # last chance to honour a cancel
        store.update(job_id, status="done", stage="done", progress=100,
                     video_path=str(video), srt_path=str(srt) if srt else None,
                     slides=len(sections), duration=round(duration, 1))
        log.info("job=%s done sections=%d duration=%.1fs", job_id, len(sections), duration)
    except JobCancelled:
        log.info("job=%s cancelled", job_id)
        store.update(job_id, status="cancelled", stage="cancelled")
        shutil.rmtree(job_dir, ignore_errors=True)
    except PipelineError as e:
        log.warning("job=%s failed: %s", job_id, e)
        store.update(job_id, status="failed", stage="failed", error=str(e))
    except Exception:
        log.exception("job=%s crashed", job_id)
        store.update(job_id, status="failed", stage="failed", error="Something went wrong on our side.")
    finally:
        shutil.rmtree(work, ignore_errors=True)   # source file + intermediates are never kept
