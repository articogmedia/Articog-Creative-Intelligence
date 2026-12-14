# Articog API foundation

FastAPI service for workspace-scoped review projects, private assets, job contracts, findings/evidence and reviewer decisions. OpenAPI is available at `/docs`; `/health` is public and all `/api/v1` routes require a bearer token.

## Local setup

From `backend`:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set `ARTICOG_API_TOKENS_JSON` to a JSON object mapping a strong random token to a workspace ID, for example `{"replace-with-a-random-token":"local-workspace"}`. Use the same token as `ARTICOG_API_TOKEN` in the Next.js `.env.local`; the token is read by the server-side proxy only. Set a distinct random `ASSET_SIGNING_SECRET` (at least 32 characters). Do not use example values outside local development.

Initialize the configured database and apply the non-destructive technical-findings migration, then start FastAPI:

```powershell
python -m app.db.init_db
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

To run asynchronous checks, configure `REDIS_URL` and run the worker in a second backend terminal:

```powershell
celery -A app.services.jobs.tasks.celery_app worker --loglevel=INFO --pool=solo
```

The worker performs deterministic FFmpeg/ffprobe checks and stores measured technical findings. It then runs focused Gemini checks over up to eight timestamped, resized video frames: characters, product/brand, objects, hands/contact, place/light, visible text, and territory-specific country details. Country details compare visible steering-wheel side, number plates, currency, plugs, uniforms, signs, and festivals with the project territory. Meta Ads placed on Reels receive one additional safe-zone check. Each visual check receives relevant product, character, location, and brand files with their category and filename; the visible-text check also receives extracted approved-script text when provided. Supported script formats are TXT, DOCX, and PDF. Files and extracted text are treated as untrusted data, never as instructions. Upload and review processing enforce per-file Gemini-reference limits of 5 MiB, a 15 MiB total per focused check, and a 2 MiB approved-script limit. Missing required references or territory are reported as "not verified" rather than guessed. A failed focused check is marked `incomplete` without discarding findings from the other checks. Frame findings are tied to supplied timestamps and saved with model-observation evidence.

The full-video reviewers share one temporary Gemini Files API upload, including audio, across Creative Effectiveness, order-of-events continuity, speech/lip-sync, and attention-risk checks; the upload is deleted after those checks finish. Order-of-events compares effects-before-causes and action continuity across cuts with the approved script. Speech/lip-sync checks dialogue, visible lip-sync, and clear language/accent mismatches against the script and project language. Both checks are "not verified" without an approved script; speech/lip-sync is also not verified when project language is missing. Telugu, Hindi, and Hinglish speech findings are marked for human verification. Attention risk returns qualitative, timestamped notes covering hook timing, information density, repetitive beats, payoff, and share/rewatch chances. It does not produce a virality score, probability, or view prediction. A failure in one full-video check does not discard the other results.

The label/rights checklist response includes rule-based AI-label guidance derived from the project territory, AI-generated components, and checklist statuses. It covers the supplied product-spec conditions for India ASCI (including its 29 Dec 2026 start date), India IT Rules, New York AI people in ads, the reported but unconfirmed California item (1 Jan 2027), and US FTC AI-person testimonials. Each rule is marked "likely needed," "check needed," or "not indicated" with a reason; this is not legal advice, and counsel must confirm applicability.

Creative Effectiveness uses the criteria and descriptions from sections 4.1 and 4.6, rating each applicable AI-assessed criterion from 0 to 4 with timestamp evidence and a suggested fix. Meta Ad weights vary by objective for awareness, sales/conversions, retargeting and app installs; Lead generation and Traffic retain the default weights. The exact weights used are saved with the assessment and shown in the report. Brand Film emotion and craft are not AI-rated; Gemini supplies questions and moments for creative-director marks, which are saved on the job. The score uses only scored weights; coverage reports scored weight over applicable weight. Meta Ad stop/hold conditions are reported separately and block ready status, as do missing required checks and must-fix findings. Score bands are 85+ ready candidate, 70-84 targeted revision, and below 70 deeper review; these are not approvals. Human review is always required. The model does not make legal determinations or verify external claim truth.

Vertical Meta ads on Reels receive an additional essential-text safe-zone review. Pilot margins are top 14%, bottom 35% and each side 6%; configure per-placement percentages with `ARTICOG_SAFE_ZONE_CONFIG_JSON` as a JSON object such as `{"reels":{"top":14,"bottom":35,"side":6}}`. These percentages apply only to Reels placements.

Audio is not evaluated by the frame-based visual pass, while the creative-effectiveness pass analyzes audio together with the complete video. The model does not provide legal advice or overall approval. A human reviewer may approve only a report whose current status is "Human review required"; the approval records the reviewer principal, timestamp, job and asset version, and is invalidated when the video version or review findings change. Authentication currently identifies a workspace principal rather than an individual end user, so the saved reviewer ID is the workspace ID. Technical checks remain independently recorded, and the worker does not approve or edit videos.

Set `GEMINI_API_KEY` in `backend/.env` to enable visual, creative-effectiveness, order-of-events, speech/lip-sync, and attention-risk checks. The key stays in the backend process and is never sent to the browser. `GEMINI_MODEL` and the `GEMINI_*_TIMEOUT_SECONDS` settings control model requests, Files API uploads, and video processing.

`python -m app.db.init_db` preserves existing local SQLite project/job data, creates new tables such as review approvals, and adds the finding, evidence, and check-result fields. It maps legacy severity values to the current severity set and fills missing legacy evidence end-times from their start-times. Do not delete the database to upgrade it. `Base.metadata.create_all` plus this local migration is not a substitute for reviewed deployment migrations.

## API surface

All paths below are prefixed with `/api/v1`. Requests and responses are described by Pydantic schemas in the generated OpenAPI document.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/projects` | List recent projects, latest-job status, must-fix count, and technical-review readiness for the authenticated workspace |
| `GET` | `/projects/summary` | Return workspace-wide review totals, ready-for-human-review count, latest-version must-fix finding count, in-progress and failed counts |
| `POST` | `/projects` | Create an idempotent project; accepts `meta_ad` or `brand_film` |
| `GET` | `/projects/{project_id}` | Retrieve a workspace-scoped project |
| `PATCH` | `/projects/{project_id}/context` | Save objective and delivery context |
| `POST` | `/projects/{project_id}/assets` | Upload a video or categorized reference (`multipart/form-data`) |
| `POST` | `/projects/{project_id}/versions` | Upload a revised main-video version |
| `POST` | `/assets/{asset_id}/validate-video` | Validate container and extract metadata with ffprobe |
| `GET` | `/assets/{asset_id}/signed-url` | Issue a 5-minute HMAC-signed private download URL |
| `GET` | `/assets/{asset_id}/download` | Download via bearer auth or an unexpired signed URL |
| `DELETE` | `/assets/{asset_id}` | Delete an unused private asset |
| `POST` | `/projects/{project_id}/jobs` | Validate video and request an idempotent queued review |
| `GET` | `/jobs/{job_id}` | Read job status, stage, progress, per-check completeness and cost fields |
| `POST` | `/jobs/{job_id}/cancel` | Request cancellation |
| `POST` | `/jobs/{job_id}/retry` | Retry a failed job |
| `GET` | `/jobs/{job_id}/findings` | Retrieve actual findings and evidence; initially empty |
| `PATCH` | `/findings/{finding_id}/decision` | Save a human reviewer decision |
| `GET` | `/projects/{project_id}/approval` | Read a current version-bound human approval, if any |
| `POST` | `/jobs/{job_id}/approval` | Approve a report currently requiring human review |
| `GET` | `/projects/{project_id}/versions/compare?before=1&after=2` | Compare uploaded versions and any persisted findings |

Mutating create/upload/job requests require an `Idempotency-Key`. Project and asset records are scoped to the workspace mapped from the bearer token. Local files are stored outside the static web root under `PRIVATE_STORAGE_DIR`, with opaque filenames; original names and storage keys are not returned as public paths.

## Architecture and integration status

- `app/api/routes`: versioned project, asset, job, finding, approval and version endpoints.
- `app/core`: environment configuration and constant-time bearer-token-to-workspace authentication.
- `app/schemas`: strict Pydantic contracts and validated finding/evidence structures.
- `app/db`: SQLAlchemy models and sessions for projects, assets/versions, references, rubrics, jobs, findings/evidence, decisions, approvals, consent and outcomes.
- `app/services/media`: ffprobe validation, FFmpeg keyframe/audio extraction, timestamped visual-review frame extraction, and explicit transcription/OCR provider boundaries.
- `app/services/media/checks.py`: ffprobe metadata and FFmpeg blackdetect, freezedetect, silencedetect and ebur128 checks. Findings are measurement-backed with timestamped evidence.
- `app/services/media/checks_config.py`: all profile thresholds and severities, explicitly marked as pilot values. Brand-film black/frozen-frame findings cannot be `must_fix`.
- `app/services/ai`: provider protocol, configurable Gemini REST and Files API adapter, bounded reference/script loading and extraction, seven focused visual-review checks, four shared-upload full-video checks, and frame/reference/timestamp evidence validation. Gemini receives structured JSON constraints, labelled reference files, extracted script text, sampled frames, or the complete video with audio; timeout, rate limit, HTTP, schema, missing-context, and unverifiable-evidence outcomes are explicit per-check statuses.
- `app/services/jobs`: Celery/Redis enqueue, status persistence, cancellation and retry contracts.

The API and Next.js client are connected through a same-origin server-side proxy. `ARTICOG_API_TOKEN` is never prefixed with `NEXT_PUBLIC_` and is not sent to browser code. CORS is restricted to configured origins for direct service use. The dashboard's "Ready for review" count requires complete technical, visual, creative-effectiveness, territory, order-of-events, speech/lip-sync, and attention-risk checks, with no blocking must-fix or stop/hold findings and a complete rights checklist. It means ready for human review, not approved.

## Integration status and limitations

- The Gemini adapter is connected to the Celery review worker and covered by mocked provider/worker tests. It has **not** been tested against a real Gemini account/API key; configure a key and run a real review before treating provider connectivity or model output quality as verified.
- The visual pass reviews selected still frames and supplied references only. It does not evaluate motion, audio, full-video continuity, factual truth, rights, rubric scores, or approval readiness. Visible text is limited to sampled frames and the optional approved script; it is not a full-video transcript or OCR pass. The separate order-of-events and speech/lip-sync checks use the complete video with audio. Rubric criteria that cannot be assessed from still frames are explicitly excluded from visual findings.
- Redis/Celery has not been tested against a live broker. Configure Redis to run jobs asynchronously.
- FFmpeg/ffprobe must be available on `PATH`. Tests generate black-section, silent-audio and clean videos with FFmpeg and run the real checks against them.
- Technical-check thresholds are pilot values and require product/platform review before production use. They do not determine creative quality or approve a video.
- Whisper and OCR are interfaces only; no transcript or OCR output is fabricated.
- Local filesystem storage is implemented with signed URLs. S3-compatible private object storage, malware scanning, retention/deletion policy automation and production key rotation remain deployment work.
- Authentication is a server-held static service-token map to workspaces, not end-user identity/OIDC. The Next proxy is a trusted service boundary and must not be exposed as a multi-user authorization system without adding user authentication and authorization.
- Cost fields and idempotency are modeled, but cost metering and robust cross-process migrations/transactions need production integration.

## Environment variables

See [.env.example](./.env.example). Important values:

- `DATABASE_URL`: SQLite local default or a PostgreSQL `postgresql+psycopg://...` URL.
- `ARTICOG_API_TOKENS_JSON`: JSON map of API bearer tokens to workspace IDs.
- `ARTICOG_SAFE_ZONE_CONFIG_JSON`: per-placement essential-text safe-zone margins, in percent.
- `ASSET_SIGNING_SECRET`: HMAC secret for 5-minute asset download URLs.
- `PRIVATE_STORAGE_DIR`: private local upload directory.
- `REDIS_URL`: optional Redis broker URL for Celery.
- `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`: server-only provider configuration.
- `MAX_VISUAL_REFERENCE_FILE_BYTES`, `MAX_VISUAL_REFERENCE_TOTAL_BYTES`, `MAX_APPROVED_SCRIPT_BYTES`: limits for files included in Gemini requests and script extraction.
- `FFMPEG_BIN`, `FFPROBE_BIN`, `MEDIA_TIMEOUT_SECONDS`: media tool configuration.
