# TeachMate v2 — project context (read this first)

Turns slides / documents / images / web pages into a narrated MP4 lecture + .srt subtitles.
Stack: FastAPI, arq (Redis queue), Postgres, LibreOffice, ffmpeg, poppler, edge-tts / gTTS, Gemini (google-genai), React + Vite.
Goal of the current work: (1) multimodal input, (2) LLM-written narration, (3) RAG grounding,
(4) UI for all of it, (5) a clear answer to "why not just use Gemini/ChatGPT?".

## Request flow
POST /api/jobs (file OR url) -> saved to data/jobs/<id>/work/ -> arq worker `process_job(job_id, spec, language, script_mode)`
-> `pipeline.run_pipeline` -> status via SSE at GET /api/jobs/{id}/events -> /video, /subtitles, /script.
Job rows live in Postgres (`jobs` table, `JobStore` in jobs.py). Work folder is deleted after each job.

## Pipeline (current)
validate -> input adapter -> list[Section]
-> scripting (scripting.build_scripts: AI narration with Gemini, or plain pick_script text; stored in jobs.scripts)
-> render text card if Section.image is None (cards are drawn AFTER scripting, so only sections that already have a picture are shown to the model)
-> TTS per section (cached mp3) -> ffmpeg segment per section -> concat -> mp4 + srt.

## File map
backend/app/main.py            API routes, upload handling, URL validation, rate limit, /script
backend/app/worker.py          arq worker, cleanup cron
backend/app/pipeline.py        orchestration (stages + progress %)
backend/app/scripting.py       NEW (Phase 2) narration per section: thread pool, circuit breaker, fallback, per-section source
backend/app/llm.py             NEW (Phase 2) ALL Gemini access: describe_image, write_narration, embed, enabled(); `python -m app.llm` self-check
backend/app/jobs.py            Postgres JobStore + schema (use ALTER TABLE ... IF NOT EXISTS for new columns); `scripts JSONB` column
backend/app/config.py          pydantic Settings (limits, env vars, LLM settings)
backend/app/errors.py          PipelineError (safe to show users), JobCancelled
backend/app/models.py          Section dataclass
backend/app/inputs/            adapters: slides.py document.py image.py url.py, base.py, __init__.py (registry)
backend/app/utils/             ppt_parser, ppt_converter, file_validation (KIND_BY_EXT), card_renderer,
                               text_split, url_safety (SSRF), audio_generator, video_creator
backend/.env.example           NEW template with empty GEMINI_API_KEY (real key only in backend/.env, gitignored)
frontend/src/components/       Upload.jsx (main UI), VideoPlayer, Home, About, Use, Navbar, Footer, Contact
frontend/src/hooks/useJobEvents.js   SSE hook
frontend/src/config.js         API_URL

## Contracts (do NOT change without updating this file)
```python
# backend/app/models.py
@dataclass
class Section:
    index: int                  # 1-based
    title: str
    body: str                   # main text (for a lone image: the AI caption after scripting)
    notes: str = ""             # speaker notes (slides only)
    image: Path | None = None   # None -> pipeline renders a text card (AFTER scripting)
    source: str = ""            # filename or URL
    hidden: bool = False

# backend/app/inputs/<kind>.py  — each module exposes:
def load(src: Path | str, work: Path, report=noop_report) -> list[Section]
# src is a Path for files, a URL str for kind "url". report(stage, pct) also acts as the cancel checkpoint.

# job spec passed to the queue (main.py -> worker.process_job -> pipeline.run_pipeline)
spec = {"kind": "slides|document|image|url", "ext": ".pptx" or "", "url": "https://..." or "",
        "style": "faithful|explain|teacher"}      # style added in Phase 2 (optional; default settings.narration_style)

# backend/app/pipeline.py
def run_pipeline(job_id: str, spec: dict, language: str, script_mode: str, store: JobStore)

# backend/app/scripting.py  (Phase 2)
def will_use_ai(kind: str, script_mode: str) -> bool
def build_scripts(sections, kind, language, style, script_mode, report) -> (scripts: list[str], meta: list[dict])
# meta[i] = {"index", "title", "script", "source": "ai|fallback|text|empty"}   (stored in jobs.scripts; Phase 3 adds citations here)

# backend/app/llm.py  (Phase 2, IMPLEMENTED; the only file that imports google-genai; imports are lazy)
def enabled() -> bool                                    # provider == gemini and key present
def embed(texts: list[str]) -> list[list[float]]         # 768-dim (settings.embed_dim), L2-normalised, batches of 100
def describe_image(path: Path) -> str                    # English caption (the function has no language argument)
def write_narration(section: Section, context: list[str], language: str, style: str) -> str
STYLES: dict                                             # keys faithful|explain|teacher (main.py validates against it)
class LLMError(Exception); class LLMUnavailable(LLMError); class LLMEmpty(LLMError)
# LLMUnavailable = no key / key rejected / no usable model (breaker trips at once). LLMError = one call failed after retries.

# backend/app/utils/file_validation.py
KIND_BY_EXT: dict[str, str]   # extension -> kind; ALLOWED_EXTENSIONS = set(KIND_BY_EXT)
```
Progress stages used by the UI (Upload.jsx `STAGES`): queued, validating, converting, parsing, rendering,
scripting, narrating, encoding, done. (Phase 3 adds `indexing`.) NOTE: Upload.jsx does not know `scripting` yet; Phase 4 must add it.
Progress bands: validating 5 | converting 12 | parsing 20-22 | rendering 28-35 | scripting 36-50 (stage shows "rendering" at 36
when no AI is used) | narrating 50-70 | encoding 70-95 | done 100.

## API
POST /api/jobs  multipart: file XOR url, language, script_mode(auto|notes|slide|ai), style(faithful|explain|teacher, optional) -> 202 {job_id}
GET /api/config -> {max_upload_mb, extensions[], inputs{slides[],document[],image[],url:true}, languages[], ai_available, styles[], default_style}
GET /api/jobs/{id}  (fields include has_subtitles, has_script, source_kind), /events (SSE), /video[?download=1], /subtitles,
GET /api/jobs/{id}/script[?download=1] -> {job_id, language, script_mode, sections:[{index,title,script,source}]} or a .txt download
DELETE /api/jobs/{id}

## Supported inputs
slides: .pptx .ppt .ppsx .odp .pdf | document: .docx .doc .odt .rtf .txt .md | image: .png .jpg .jpeg .webp | url: http(s) page
- script_mode "ai" -> Gemini writes narration for every section, natively in the target language, grounded in the section text,
  speaker notes, neighbouring sections and (for sections that have a picture) the slide image.
- A lone image ALWAYS uses AI (caption -> narration), whatever script_mode says; with no LLM the job fails with a clear error.
- auto/notes/slide modes behave exactly as before (no LLM calls). Non-slide kinds narrate body text when not in "ai" mode.
- .docx with real Word Heading/Title styles is split by heading (python-docx); otherwise LibreOffice -> PDF -> text -> ~700-char chunks.

## Security / privacy notes
- URLs: http/https only, ports 80/443, every hop (incl. redirects) must resolve to a public IP; 5 MB cap, 20 s deadline.
  Known limit: DNS-rebinding between check and connect is not fully closed.
- Uploads: magic-byte checks per type; client filename never used on disk.
- Secrets live only in backend/.env (never commit; .env.example has an empty key). Never paste the key into a chat.
- Prompt injection: write_narration's system prompt treats slide/context text as untrusted data. Phase 3 must do the same for retrieved chunks.
- Privacy: in "ai" mode the document text and slide images are sent to Google's Gemini API (free tier terms apply). Mention in About/Use (Phase 4).

## Roadmap (do ONE phase per chat, in order)
- [x] Phase 0  Cleanup
- [x] Phase 1  Multimodal input adapters (tested: docx, image, URL; HTML-tag/footnote cleanup in text_split.clean_markdown)
- [x] Phase 2  LLM layer (tested: docx + script_mode=ai + language=hi gives Hindi narration and a visible /script). New files: llm.py,
              scripting.py, .env.example. Changed: config.py, jobs.py, main.py, pipeline.py, audio_generator.py (progress band),
              requirements.txt, inputs/document.py (docx headings).
- [ ] Phase 3  RAG with pgvector. PREREQUISITE: the dev machine uses a LOCAL Windows Postgres (pgAdmin) and NO Docker, so first check how to
              install the pgvector extension there (or use a hosted Postgres that has it) and `CREATE EXTENSION vector`. If Docker is
              used instead, image pgvector/pgvector:pg16. `chunks` table (id, job_id FK ON DELETE CASCADE, source, section_index, text,
              embedding vector(768)), app/rag.py (chunk, index, retrieve with <=>), adaptive policy (total text < ~12,000 chars and no
              references -> skip retrieval, pass everything as context), up to 3 reference files (`references` form field) indexed but not
              shown as slides, citations stored in the scripts JSON (meta item gets a "citations" key), stage `indexing`.
              Use llm.embed (already written; if you need a retrieval-query vs document task_type, add an optional kwarg with a default).
              Free-tier embedding calls also count against quotas: batch them and keep the 429 behaviour of llm.py.
              Files to paste: this file, llm.py, scripting.py, pipeline.py, jobs.py, config.py, main.py, worker.py, requirements.txt,
              inputs/__init__.py, inputs/document.py, utils/text_split.py, utils/file_validation.py
- [ ] Phase 4  Frontend: input tabs (File | Image | URL), reference-materials input, script_mode "ai" toggle (use /api/config.ai_available),
              narration style select (/api/config.styles), `scripting`/`indexing` STAGES labels, "Script and sources" panel + download
              script (/script, /script?download=1), warning when sections have source "fallback", copy updates in Use/About/Home.
              Files to paste: this file, Upload.jsx, Upload.css, Use.jsx, About.jsx, Home.jsx, useJobEvents.js, config handlers of main.py
- [ ] Phase 5  Differentiation + demo: comparison table, README with Mermaid diagram, A/B demo (plain chatbot vs grounded+cited+synced video),
              optional quiz generation (5 MCQs as JSON), viva Q&A prep.
- [ ] Stretch  Video/audio lecture as input (ffmpeg extract audio -> faster-whisper transcript -> Sections); script review step.

## Phase 1 acceptance tests
curl -F "file=@notes.docx" localhost:8000/api/jobs
curl -F "url=https://en.wikipedia.org/wiki/Photosynthesis" localhost:8000/api/jobs
curl -F "file=@diagram.png" localhost:8000/api/jobs
curl -F "url=http://127.0.0.1/" localhost:8000/api/jobs                 # must return 400 (SSRF blocked)
curl -F "file=@a.pdf" -F "url=https://example.com" localhost:8000/api/jobs   # must return 400 (both given)
On Windows PowerShell use curl.exe instead of curl.

## Phase 2 acceptance tests
curl.exe -F "file=@diagram.png" localhost:8000/api/jobs                                            # spoken caption (needs the LLM)
curl.exe -F "file=@notes.docx" -F "script_mode=ai" -F "language=hi" -F "style=teacher" localhost:8000/api/jobs
curl.exe localhost:8000/api/jobs/<id>/script ; curl.exe -OJ "localhost:8000/api/jobs/<id>/script?download=1"
curl.exe -F "file=@notes.docx" -F "style=bogus" localhost:8000/api/jobs                              # must return 400
curl.exe -F "file=@deck.pptx" localhost:8000/api/jobs                                              # old flow, no LLM calls
With LLM_PROVIDER=none: docx + ai still finishes with plain text (source "text"); an image job fails with a clear message.
`python -m app.llm` (from backend/) checks the key, lists usable models and tests generate + embed (expects 768 dims).

## Env vars
ALLOWED_ORIGINS, DATABASE_URL, REDIS_URL, DATA_DIR, MAX_UPLOAD_MB, MAX_SLIDES, RATE_LIMIT_PER_HOUR, TTS_PROVIDER
GEMINI_API_KEY (backend/.env only), LLM_PROVIDER (gemini|none), LLM_MODEL (default gemini-3.5-flash),
LLM_FALLBACK_MODEL (gemini-3.5-flash-lite), EMBED_MODEL (gemini-embedding-001), EMBED_DIM (768), LLM_WORKERS (2),
LLM_RETRIES (6), LLM_TIMEOUT_SECONDS (60), LLM_RPM (4 requests/minute PER MODEL, 0 = off), NARRATION_STYLE (explain), NARRATION_MAX_WORDS (120)
New pip deps: pillow, httpx, trafilatura (Phase 1), python-docx (docx headings), google-genai (Phase 2).

## Dev environment
Windows, Python 3.14 venv in backend/.venv, local Postgres (pgAdmin), Upstash Redis (rediss://), no Docker.
Run from backend/: terminal 1 `uvicorn app.main:app --reload --port 8000`, terminal 2 `python -m app.worker` (restart it after every
backend change, it does not auto-reload), terminal 3 `npm run dev` in frontend. Health check: http://localhost:8000/health
Settings read backend/.env relative to the current folder, so always start the backend processes from backend/.

## Known deviations / notes
- Adapters are plain `load()` functions in modules (not classes); `report` is an optional 3rd argument.
- Documents go LibreOffice -> PDF -> text -> ~700-char cards, except .docx with Word headings (python-docx, split per heading).
  PDFs uploaded directly are treated as slides (rendered pages). Text typed as bold normal text (not a Heading style) is not detected as a heading.
- Cards render Devanagari text only approximately (Pillow without raqm shaping); check Hindi/Marathi documents visually.
- One image per job.
- URL fetch sends a descriptive User-Agent (Wikimedia policy); 401/403/429 give a "blocks automated access" error.
  Boilerplate sections (References, External links, ...) are dropped and only the first MAX_URL_SECTIONS sections are used
  (the value in url.py is 8; earlier notes said 30). Phase 3 should summarise/retrieve rather than truncate.
- pysocks is in requirements (dev machine proxy/VPN). Ctrl+C on the arq worker on Windows prints an AttributeError about signal.SIGUSR1; harmless.
- clean_markdown strips HTML tags, markdown escapes and footnote markers ([1], [a], [citation needed]).
- Phase 2 deviations from the original plan:
  * "ai" is handled in scripting.py and main.py, not in ppt_parser.pick_script (unchanged).
  * Scripting runs BEFORE text cards are drawn (so text cards are not sent to the model); the stage is `scripting` only when AI is used.
  * spec gained an optional "style" key (per-job narration style); default comes from NARRATION_STYLE.
  * Progress bands moved: scripting 36-50, narrating 50-70 (audio_generator.py), encoding unchanged.
  * Fallback is per section with a circuit breaker (3 failures or LLMUnavailable stop LLM calls for that job); fallback text is the plain
    pick_script text, so a non-English job may then read English text with a foreign voice. /script marks such sections "fallback".
  * Lone image: always AI; no plain fallback (the job fails with a clear message if the LLM is unavailable).
  * llm.py: per-model RPM limiter, rotates between LLM_MODEL and LLM_FALLBACK_MODEL on 429/5xx, honours Gemini's "retry in Ns", skips a
    model for 30 minutes when it is "not found" or has no quota left, disables automatic function calling.
    Free tier observed: 5 requests/minute per model and frequent 503 "high demand"; a 12-section AI job takes several minutes.
  * Model names change often (the docs listed several Flash generations); verify with `python -m app.llm` and override via .env.
  * Image captions are English (describe_image has no language argument); the narration is then written in the target language.
  * max_script_chars cuts at a sentence end; narration length is set by NARRATION_MAX_WORDS.
- Image-only jobs now need the LLM (silent videos are no longer produced).
