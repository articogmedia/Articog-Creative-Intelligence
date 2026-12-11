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

Initialize the configured database and start FastAPI:

```powershell
python -m app.db.init_db
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

To start the optional queue worker, configure `REDIS_URL` and run in a second backend terminal:

```powershell
celery -A app.services.jobs.tasks.celery_app worker --loglevel=INFO --pool=solo
```

The current worker deliberately marks work failed with `REVIEW_PROCESSOR_NOT_CONFIGURED`. It does not create analysis results. `Base.metadata.create_all` is for local bootstrap only; add and apply reviewed database migrations before deployment.

## API surface

All paths below are prefixed with `/api/v1`. Requests and responses are described by Pydantic schemas in the generated OpenAPI document.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/projects` | List recent projects for the authenticated workspace |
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
| `GET` | `/jobs/{job_id}` | Read job status, stage, progress and cost fields |
| `POST` | `/jobs/{job_id}/cancel` | Request cancellation |
| `POST` | `/jobs/{job_id}/retry` | Retry a failed job |
| `GET` | `/jobs/{job_id}/findings` | Retrieve actual findings and evidence; initially empty |
| `PATCH` | `/findings/{finding_id}/decision` | Save a human reviewer decision |
| `GET` | `/projects/{project_id}/versions/compare?before=1&after=2` | Compare uploaded versions and any persisted findings |

Mutating create/upload/job requests require an `Idempotency-Key`. Project and asset records are scoped to the workspace mapped from the bearer token. Local files are stored outside the static web root under `PRIVATE_STORAGE_DIR`, with opaque filenames; original names and storage keys are not returned as public paths.

## Architecture and integration status

- `app/api/routes`: versioned project, asset, job, finding and version endpoints.
- `app/core`: environment configuration and constant-time bearer-token-to-workspace authentication.
- `app/schemas`: strict Pydantic contracts and validated finding/evidence structures.
- `app/db`: SQLAlchemy models and sessions for projects, assets/versions, references, rubrics, jobs, findings/evidence, decisions, consent and outcomes.
- `app/services/media`: ffprobe validation, FFmpeg keyframe/audio extraction, and explicit transcription/OCR provider boundaries.
- `app/services/ai`: provider protocol and configurable Gemini REST adapter. Provider timeouts, rate limits, HTTP errors, malformed JSON and schema violations fail explicitly.
- `app/services/jobs`: Celery/Redis enqueue, status persistence, cancellation and retry contracts.

The API and Next.js client are connected through a same-origin server-side proxy. `ARTICOG_API_TOKEN` is never prefixed with `NEXT_PUBLIC_` and is not sent to browser code. CORS is restricted to configured origins for direct service use.

## Not complete or tested

- The Gemini adapter has **not** been tested against a real Gemini account/API key and is not invoked by the worker.
- Redis/Celery has not been tested against a live broker. The worker currently fails explicitly because the review pipeline is intentionally not implemented.
- FFmpeg/ffprobe extraction requires those binaries on `PATH`; unit tests mock ffprobe and a separate local end-to-end check validated a generated MP4 with the installed binaries.
- Whisper and OCR are interfaces only; no transcript or OCR output is fabricated.
- Local filesystem storage is implemented with signed URLs. S3-compatible private object storage, malware scanning, retention/deletion policy automation and production key rotation remain deployment work.
- Authentication is a server-held static service-token map to workspaces, not end-user identity/OIDC. The Next proxy is a trusted service boundary and must not be exposed as a multi-user authorization system without adding user authentication and authorization.
- Cost fields and idempotency are modeled, but cost metering and robust cross-process migrations/transactions need production integration.

## Environment variables

See [.env.example](./.env.example). Important values:

- `DATABASE_URL`: SQLite local default or a PostgreSQL `postgresql+psycopg://...` URL.
- `ARTICOG_API_TOKENS_JSON`: JSON map of API bearer tokens to workspace IDs.
- `ASSET_SIGNING_SECRET`: HMAC secret for 5-minute asset download URLs.
- `PRIVATE_STORAGE_DIR`: private local upload directory.
- `REDIS_URL`: optional Redis broker URL for Celery.
- `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`: server-only provider configuration.
- `FFMPEG_BIN`, `FFPROBE_BIN`, `MEDIA_TIMEOUT_SECONDS`: media tool configuration.
