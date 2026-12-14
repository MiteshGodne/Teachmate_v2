# TeachMate v2 — project context (read this first)
 
Turns slides / documents / images / web pages into a narrated MP4 lecture + .srt subtitles.
Stack: FastAPI, arq (Redis queue), Postgres, LibreOffice, ffmpeg, poppler, edge-tts / gTTS, React + Vite.
Goal of the current work: (1) multimodal input, (2) LLM-written narration, (3) RAG grounding,
(4) UI for all of it, (5) a clear answer to "why not just use Gemini/ChatGPT?".
 
## Request flow
POST /api/jobs (file OR url) -> saved to data/jobs/<id>/work/ -> arq worker `process_job(job_id, spec, language, script_mode)`
-> `pipeline.run_pipeline` -> status via SSE at GET /api/jobs/{id}/events -> /video, /subtitles.
Job rows live in Postgres (`jobs` table, `JobStore` in jobs.py). Work folder is deleted after each job.
 
## Pipeline (current)
validate -> input adapter -> list[Section] -> render text card if Section.image is None
-> pick narration text -> TTS per section (cached mp3) -> ffmpeg segment per section -> concat -> mp4 + srt.
 
## File map
backend/app/main.py            API routes, upload handling, URL validation, rate limit
backend/app/worker.py          arq worker, cleanup cron
backend/app/pipeline.py        orchestration (stages + progress %)
backend/app/jobs.py            Postgres JobStore + schema (use ALTER TABLE ... IF NOT EXISTS for new columns)
backend/app/config.py          pydantic Settings (limits, env vars)
backend/app/errors.py          PipelineError (safe to show users), JobCancelled
backend/app/models.py          Section dataclass
backend/app/inputs/            adapters: slides.py document.py image.py url.py, base.py, __init__.py (registry)
backend/app/utils/             ppt_parser, ppt_converter, file_validation (KIND_BY_EXT), card_renderer,
                               text_split, url_safety (SSRF), audio_generator, video_creator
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
    body: str                   # main text
    notes: str = ""             # speaker notes (slides only)
    image: Path | None = None   # None -> pipeline renders a text card
    source: str = ""            # filename or URL
    hidden: bool = False
 
# backend/app/inputs/<kind>.py  — each module exposes:
def load(src: Path | str, work: Path, report=noop_report) -> list[Section]
# src is a Path for files, a URL str for kind "url". report(stage, pct) also acts as the cancel checkpoint.
 
# job spec passed to the queue (main.py -> worker.process_job -> pipeline.run_pipeline)
spec = {"kind": "slides|document|image|url", "ext": ".pptx" or "", "url": "https://..." or ""}
 
# backend/app/pipeline.py
def run_pipeline(job_id: str, spec: dict, language: str, script_mode: str, store: JobStore)
 
# backend/app/utils/file_validation.py
KIND_BY_EXT: dict[str, str]   # extension -> kind; ALLOWED_EXTENSIONS = set(KIND_BY_EXT)
 
# PLANNED (Phase 2) backend/app/llm.py
def embed(texts: list[str]) -> list[list[float]]
def describe_image(path: Path) -> str
def write_narration(section: Section, context: list[str], language: str, style: str) -> str
```
Progress stages used by the UI (Upload.jsx `STAGES`): queued, validating, converting, parsing, rendering,
narrating, encoding, done. (Phase 2 adds `scripting`, Phase 3 adds `indexing`.)
Progress bands: validating 5 | converting 12 | parsing 20-22 | rendering 28-36 | narrating 40-70 | encoding 70-95 | done 100.
 
## API
POST /api/jobs  multipart: file XOR url, language, script_mode(auto|notes|slide)  -> 202 {job_id}
GET /api/config -> {max_upload_mb, extensions[], inputs{slides[],document[],image[],url:true}, languages[]}
GET /api/jobs/{id}, /events (SSE), /video[?download=1], /subtitles; DELETE /api/jobs/{id}
 
## Supported inputs (after Phase 1)
slides: .pptx .ppt .ppsx .odp .pdf | document: .docx .doc .odt .rtf .txt .md | image: .png .jpg .jpeg .webp | url: http(s) page
Non-slide kinds narrate their body text (script_mode forced to "slide"). A lone image is silent until Phase 2.
 
## Security notes
- URLs: http/https only, ports 80/443, every hop (incl. redirects) must resolve to a public IP; 5 MB cap, 20 s deadline.
  Known limit: DNS-rebinding between check and connect is not fully closed.
- Uploads: magic-byte checks per type; client filename never used on disk.
- Secrets live only in backend/.env (never commit). Redis URL in config.py defaults to localhost.
 
## Roadmap (do ONE phase per chat, in order)
- [x] Phase 0  Cleanup: rotate leaked Redis creds, default redis_url = localhost, rename DockerFile -> Dockerfile, branch multimodal-rag
- [x] Phase 1  Multimodal input adapters (done; tested: docx, image, URL; includes HTML-tag/footnote cleanup fix in text_split.clean_markdown)
- [ ] Phase 2  LLM layer. FIRST web-search the current Gemini model names and google-genai SDK usage, and check the SDK works on
              Python 3.14 (dev machine). llm.py (google-genai, behind the interface above), config keys (llm_provider, gemini_api_key,
              llm_model, embed_model, llm_workers), `scripting` stage between parsing and narrating, image captions for
              image sections, styles faithful|explain|teacher, narration written natively in the target language,
              fallback to pick_script when no key / LLM error, script_mode "ai", `scripts JSONB` column + GET /api/jobs/{id}/script,
              semaphore for rate limits.
              Files to paste: this file, pipeline.py, ppt_parser.py, config.py, audio_generator.py, jobs.py, main.py, models.py,
              inputs/image.py, requirements.txt  (jobs.py/main.py needed for the scripts column, /script endpoint and script_mode "ai")
- [ ] Phase 3  RAG with pgvector: Postgres image pgvector/pgvector:pg16, `CREATE EXTENSION vector`, `chunks` table
              (id, job_id FK ON DELETE CASCADE, source, section_index, text, embedding vector(768)), app/rag.py
              (chunk, index, retrieve with <=>), adaptive policy (total text < ~12,000 chars and no references -> skip retrieval,
              pass everything as context), up to 3 reference files (`references` form field) indexed but not shown as slides,
              citations stored in scripts JSON.
              Files to paste: this file, llm.py, pipeline.py, jobs.py, config.py, main.py, requirements.txt, Dockerfile
- [ ] Phase 4  Frontend: input tabs (File | Image | URL), reference-materials input, narration style select, new STAGES labels,
              "Script and sources" panel + download script, copy updates in Use/About/Home.
              Files to paste: this file, Upload.jsx, Upload.css, Use.jsx, About.jsx, Home.jsx, useJobEvents.js, config handlers of main.py
- [ ] Phase 5  Differentiation + demo: comparison table, README with Mermaid diagram, A/B demo (plain chatbot vs grounded+cited+synced video),
              optional quiz generation (5 MCQs as JSON), viva Q&A prep.
- [ ] Stretch  Video/audio lecture as input (ffmpeg extract audio -> faster-whisper transcript -> Sections); script review step.
 
## Phase 1 acceptance tests
curl -F "file=@notes.docx" localhost:8000/api/jobs
curl -F "url=https://en.wikipedia.org/wiki/Photosynthesis" localhost:8000/api/jobs
curl -F "file=@diagram.png" localhost:8000/api/jobs
curl -F "url=http://127.0.0.1/" localhost:8000/api/jobs                 # must return 400 (SSRF blocked; port 8000 is rejected earlier by the port rule)
curl -F "file=@a.pdf" -F "url=https://example.com" localhost:8000/api/jobs   # must return 400 (both given)
On Windows PowerShell use curl.exe instead of curl. Each valid job produces a playable MP4 (image one is silent for now). Existing pptx/pdf flow must still work.
 
## Env vars
ALLOWED_ORIGINS, DATABASE_URL, REDIS_URL, DATA_DIR, MAX_UPLOAD_MB, MAX_SLIDES, RATE_LIMIT_PER_HOUR, TTS_PROVIDER
New pip deps in Phase 1: pillow, httpx, trafilatura
GEMINI_API_KEY (Phase 2; already added to backend/.env, which is gitignored; never paste it into a chat)
 
## Dev environment
Windows, Python 3.14 venv in backend/.venv, local Postgres (pgAdmin), Upstash Redis (rediss://), no Docker.
Run: terminal 1 `uvicorn app.main:app --reload --port 8000`, terminal 2 `python -m app.worker` (restart it after every backend change,
it does not auto-reload), terminal 3 `npm run dev` in frontend. Health check: http://localhost:8000/health
 
 
## Known deviations / notes
- Adapters are plain `load()` functions in modules (not classes); `report` is an optional 3rd argument.
- Documents (docx/doc/odt/rtf) go LibreOffice -> PDF -> text -> ~700-char cards; PDFs uploaded directly are treated as slides (rendered pages).
- Cards render Devanagari text only approximately (Pillow without raqm shaping) — check Hindi/Marathi documents visually.
- One image per job in Phase 1.
- URL fetch sends a descriptive User-Agent (Wikimedia policy); sites that return 401/403/429 give a "blocks automated access" error.
- Tested on Windows with 3 terminals (uvicorn app.main:app --reload, python -m app.worker, npm run dev). No Docker used locally.
- URL pages: boilerplate sections (References, External links, See also...) are dropped and only the first MAX_URL_SECTIONS (30) sections are used, instead of failing on long pages. Phase 2/3 (LLM + RAG) should summarize rather than truncate.
- pysocks added to requirements (needed on the dev machine, likely because of a proxy/VPN setting).
- Ctrl+C on the arq worker on Windows prints an AttributeError about signal.SIGUSR1; harmless.
- clean_markdown strips HTML tags (<sup>, <sub>, <br/>, also backslash-escaped), markdown escapes and footnote markers like [1], [a], [citation needed]
  (trafilatura's markdown output leaked these into narration and cards).
- Image-only jobs are silent 3-second videos until Phase 2 adds describe_image captions.
 
## How to continue in a new chat
Opening prompt:
  "I'm continuing a project. Read PROJECT_CONTEXT.md and implement ONLY Phase N. Give me the complete contents of every file you
   change or create. Don't change the contracts listed in the context file."
Closing prompt:
  "Update PROJECT_CONTEXT.md: tick this phase, list new files and env vars, and note any deviations from the plan."
 