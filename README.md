# Articog Creative Intelligence

Articog is a video-review workspace for creative review and buyer-specific Delivery QC. The Next.js app provides project setup, review details, findings and evidence, reviewer decisions, label/rights checks, report exports, and video-version history. FastAPI provides workspace-scoped storage and review APIs.

## What reviews do

- Uploaded videos are validated with ffprobe. Background review jobs run deterministic technical checks for metadata, black/frozen frames, silence, and loudness.
- PySceneDetect chooses representative scene frames; local PaddleOCR reads on-screen text and coordinates, with selected Reels, Stories or Feed placement margins checked against OCR positions. Faster Whisper locally transcribes extracted audio with timestamps and compares it with the approved script. Local model steps that fail are marked incomplete, never passed; Telugu, Hindi, and Hinglish speech findings require human verification. Model versions, licenses, and setup notes are in [docs/DEPENDENCIES.md](./docs/DEPENDENCIES.md).
- When `AI_PROVIDER=gemini` and `GEMINI_API_KEY` are configured, the worker runs separate checks for characters, product/brand, objects, hands/contact, place/light, visible text, country details, full-video order-of-events, speech/lip-sync, creative effectiveness, and attention risk. It uses relevant uploaded references, shares one temporary full-video upload for full-video reviewers, then deletes that upload. It extracts approved-script text from TXT, DOCX, and PDF files. Missing references are reported as not verified; files are treated as data, and size-limited. Optional `AI_PROVIDER=local` sends selected image frames and references to a configured OpenAI-compatible local endpoint; the app does not fetch models, and an unavailable or invalid response remains incomplete.
- Creative Effectiveness sends the complete video, including audio, to Gemini via the Files API. Meta Ads and Brand Films are assessed against the weighted criteria in sections 4.1 and 4.6, with 0-4 ratings, timestamp evidence, suggested fixes, score, and coverage. Brand Film emotion and craft receive AI questions and timestamped moments for creative-director marks. Missing criteria stay out of the score and lower coverage; a missing required check blocks ready status. Meta Ad stop/hold flags and must-fix findings take precedence over a score. A score is never approval.
- Rubric criteria and weights are editable by admins and creative directors in the Rubric editor and stored as validated, versioned JSON profiles in `backend/app/rubrics/`. New jobs pin the active rubric version, and reports use the saved assessment weights so later rubric edits do not rewrite old results. See [backend/README.md](./backend/README.md#editing-review-rubrics) for versioning and editing instructions.
- AI-label guidance uses the project's territory, selected AI-generated components, and label/rights checklist to show "likely needed," "check needed," or "not indicated" with a reason for the India ASCI synthetic content labelling guidelines (effective 29 December 2026), India IT Rules, New York, California, and US FTC considerations. California SB 1050 takes effect 1 January 2027; from that date, an ad prominently featuring a synthetic performer (AI-generated and not recognisable as a real person, including voice) requires a clear and conspicuous disclosure with wording substantially similar to "This performance features a synthetic performer" or "No human performer is depicted." Keep prominence and performer status as check needed when unknown. This is not legal advice; counsel must confirm applicability.
- Attention risk is presented as qualitative, time-coded notes on hook timing, information density, repetitive beats, payoff, and share/rewatch chances. It does not produce a virality score, probability, or view prediction.
- YouTube ads receive public-definition ABCD checks for in-stream skippable/non-skippable, bumper, Shorts, and Demand Gen placements. First-five-second brand detection uses timestamped OCR and local speech evidence; provider-dependent checks remain not verified without a configured provider. These checks do not approve ads and do not use Google's ABCD Detector.
- Standard review is the default. Quick scan is optional fast triage: it runs technical checks and one attention-risk pass only; all omitted checks remain incomplete. Its report is not a release certificate, cannot reach ready-for-human-approval status, and a person makes the final decision.
- Delivery QC compares measurable FFmpeg/ffprobe results from the actual master with a pinned buyer profile. Workspace admins and QC leads can create and version profiles in Delivery Profiles; bundled examples remain read-only. Unknown values stay not verified, and existing jobs keep their profile snapshot. Optional VMAF runs locally only when a reference master is supplied; its score is informational, not a buyer pass or approval. An example-only profile is included and must be replaced with the buyer's current sheet.
- Feature-film projects use film mode, require producer-recorded written consent for footage destination, retention, and authorized viewers, and do not produce an aggregate score. Scene summaries, source presentation timestamps, drop-frame mode, continuity states, evidence references, and Keep/Discuss/Fix decisions are scene-indexed; the story and original-frame passes stay incomplete until actually reviewed. Editable genre guidance and rough-cut decision ownership live in `backend/app/config/film_review_guidance.json`.
- Findings include evidence and suggested fixes. Reviewers can accept, reject, or mark findings intentional; rejected and intentional findings require a reason and are excluded from must-fix totals.
- Findings on AI-generated shots may include an optional regeneration prompt with known model, reference assets, and constraints; the report does not assume the editor must regenerate.
- Uploading a revised video keeps it in the same project, creates a new version, and can start a new review job. Version history and comparisons are available in Review Details.

The app does not provide legal advice or approve videos. A completed review is not an approval; human review remains required. AI-label guidance is informational only and counsel must confirm legal applicability.

## Secrets

Copy `.env.example` to `.env.local` for local development, and generate required secrets locally (for example, `python -c "import secrets; print(secrets.token_urlsafe(48))"`). Never commit real secret values. If a secret was ever committed, rotate it immediately; deleting it from the current file does not remove it from Git history. For Vercel, set `DEMO_MODE` and `DEMO_SESSION_SECRET` in the project settings, not in files.

## Language verification and offline learning

Transcript and OCR-derived findings for Telugu, Hindi, Hinglish and project-declared accents remain blocked until a reviewer confirms or corrects the text. Confirmation and correction are audited and invalidate approval. The offline `python -m app.cli learning --minimum 100 --out learning_report.md` command reports consented independent outcomes and refuses to produce a forecast below the configured minimum. It prints "prediction unavailable" when insufficient data exists and never applies learned rubric weights automatically.

## Run locally

Requires Node.js 20.9+, Python 3.11+, and FFmpeg/ffprobe. Redis is required for asynchronous Celery jobs.

1. Copy the root `.env.example` to `.env.local`. It sets the server-side `ARTICOG_API_URL` to `http://127.0.0.1:8000`; the app uses the backend session cookie for authentication. Restart `npm run dev` after creating or changing `.env.local` because Next.js reads environment files at startup.
2. In a backend terminal:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Configure ASSET_SIGNING_SECRET in backend/.env.
python -m app.db.init_db
# Create the initial admin account (no public signup is available).
python -m app.cli create-user --workspace-id local-workspace --email admin@example.com --name "Workspace Admin" --role admin
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The `create-user` command prompts for a password and confirmation. Use the same `workspace_id` for users who should share projects. To keep existing local data, create the first user with the workspace ID previously associated with that data.

### Backend-free demo mode

Set `DEMO_MODE=true` in the server-side `.env.local` to run the sample workspace without FastAPI. Set `DEMO_SESSION_SECRET` to a private random value of at least 32 characters; generate and configure a separate value in Vercel environment settings. Restart `npm run dev` after changing either setting. Leave `DEMO_MODE` unset or `false` for the real backend login and normal authenticated API behavior.

Demo sign-in accepts any non-empty email and password. It stores neither, and uses a signed, HttpOnly, SameSite=Lax cookie (Secure in production). The persistent banner identifies invented sample data. The sample workspace includes a 24-second home-service Meta ad for lead generation (Fix first, two must-fix findings, score 64 versus 51 in the prior version) and a Brand Film with Emotion and Craft items marked for creative-director discussion. No sample video is included, and no real inference ran. Uploads, review jobs, edits, deletion, and approval are unavailable and do not contact the backend. Do not use demo mode to review real videos or present fixture findings as real analysis.

For asynchronous checks and automatic daily retention cleanup, set `REDIS_URL` and run the worker and Celery Beat from `backend`:

```powershell
celery -A app.services.jobs.tasks.celery_app worker --loglevel=INFO --pool=solo
```

In another backend terminal, start the scheduled cleanup:

```powershell
celery -A app.services.jobs.tasks.celery_app beat --loglevel=INFO
```

The first local OCR/transcription run downloads the selected models into package-managed caches. Pre-warm models before running workers without outbound network access. Set `GEMINI_API_KEY` in `backend/.env` to enable the separate Gemini-based review checks; local scene detection, OCR, and transcription do not require paid inference APIs. The key stays in the backend process. Configure `GEMINI_MODEL`, `GEMINI_VIDEO_FPS` (0-24), media resolution, request timeouts, and Files API upload/processing timeouts as needed. Short videos up to `GEMINI_SHORT_AD_MAX_DURATION_SECONDS` use `GEMINI_SHORT_AD_MEDIA_RESOLUTION` for extra detail.

An optional local vision provider can be selected with `AI_PROVIDER=local`, `LOCAL_AI_BASE_URL`, and `LOCAL_AI_MODEL` in `backend/.env`. This endpoint must already be running; the app samples video frames and sends them to the configured endpoint without downloading a model. Local usage is labelled at zero cost. Check the configured model's licence and commercial-use terms before use; see [docs/DEPENDENCIES.md](./docs/DEPENDENCIES.md#optional-local-vision-model-endpoint).

The review setup estimates cost and processing time from video duration, configured frame rate and media resolution, model prices, and the maximum configured Gemini retries before submission. `GEMINI_MAX_RETRIES` defaults to 3 and retries 429/503 responses with increasing delays. Set `GEMINI_MODEL_PRICES_JSON` to current input/output USD prices for the selected models, and choose `GEMINI_JOB_COST_LIMIT_USD`; the sample prices in environment examples are illustrative, not provider quotes. Each paid response is metered from returned token usage against the same per-job cost cap, including billed retry attempts. A reached cap stops subsequent paid calls and marks the review incomplete.

3. In a second terminal at the project root:

```powershell

Compare Gemini and the configured local endpoint against the same pilot clips (this makes real calls and may incur paid Gemini usage):

```powershell
python -m app.cli evaluate --manifest pilot.json --runs 3 --out ./pilot_results --compare-providers
```powershell
npm install
npm run dev
```

Open http://localhost:3000 and sign in with the account created above. API routes, detailed health, media downloads, and application pages require a session; `/health/live` is a public probe that returns only `{"status":"ok"}`. Interactive API documentation is disabled.

## Run with Docker Compose

Docker Compose builds the Next.js website and the shared backend image, then starts the API, Redis, Celery worker, and Celery Beat. Only `ASSET_SIGNING_SECRET` is required to start the stack. Safe-zone profiles load from the bundled backend config by default. Without `GEMINI_MODEL_PRICES_JSON`, the cost estimate reports that pricing is not configured and paid AI checks remain incomplete; no paid AI calls are made. Configure a price table and `GEMINI_API_KEY` only when ready to enable metered Gemini checks.

```powershell
Copy-Item .env.compose.example .env
# Generate a unique secret locally, then set ASSET_SIGNING_SECRET in .env.
python -c "import secrets; print(secrets.token_urlsafe(48))"
# Edit .env and set the generated value for ASSET_SIGNING_SECRET.
docker compose up --build
```

In another terminal, confirm the API container is healthy and create the first admin:

```powershell
docker compose ps
docker compose exec api python -m app.cli create-user --workspace-id local-workspace --email admin@example.com --name "Workspace Admin" --role admin
```

The create-user command prompts for a password. Sign in at http://localhost:3000, then check http://localhost:8000/health/live; this public endpoint returns exactly `{"status":"ok"}`. Detailed `/health` remains authenticated. Compose health checks cover Redis, the `/health/live` API probe, worker and Beat broker/worker connectivity, and the website; dependent services wait for healthy prerequisites. The API initializes the configured database before accepting requests. Existing `DATABASE_URL` support is retained: by default, API, worker, and Beat share the persistent `sqlite-data` volume at `/data/articog.db`; for PostgreSQL, set `DATABASE_URL` in `.env` to the same `postgresql+psycopg://...` connection string for every service. The included Redis container is internal to the Compose network; `REDIS_URL` can be overridden for an external broker.

To use the optional PostgreSQL service, first set a unique URL-safe `POSTGRES_PASSWORD` in the ignored local `.env` and set `DATABASE_URL` to `postgresql+psycopg://articog:<same-password>@postgres:5432/articog`. Then start the database and wait for its health check before starting the stack:

```powershell
docker compose --profile postgres up -d --wait postgres
docker compose --profile postgres up --build
```

The PostgreSQL service has no published host port and is intended for local or test deployments. Its password has no default; the profile will not initialize until you set one. The default stack continues to use SQLite and starts without PostgreSQL credentials. Once the stack is healthy, check the applied database revision and model/schema parity with `docker compose exec api python -m alembic current` and `docker compose exec api python -m alembic check`.

Uploaded files persist in the shared `private-assets` volume. The worker's OCR/transcription model downloads persist in `model-cache`. Back up the SQLite and private-assets volumes together when using the default database, or back up the PostgreSQL and private-assets volumes together when using the optional database profile. `API_PORT` and `WEB_PORT` can change the published host ports; `API_BIND_ADDRESS` and `WEB_BIND_ADDRESS` default to `127.0.0.1` so host services are not exposed as plain HTTP to the network. Worker logging can be set with `CELERY_LOG_LEVEL`.

For local S3-compatible testing, set unique `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD` values in `.env`, then start MinIO with `docker compose --profile minio up -d minio`. Create a bucket in the MinIO console at http://localhost:9001, then configure `STORAGE_BACKEND=s3`, `S3_BUCKET`, `S3_ENDPOINT_URL=http://minio:9000`, `S3_REGION`, and `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` (use the same local credentials). S3 uploads require `MALWARE_SCAN_ENABLED=true` and a reachable ClamAV service; set `CLAMAV_HOST` to its Compose-network hostname. Uploads are staged locally and are not written to the bucket unless scanning succeeds. S3 downloads use presigned URLs with a maximum 15-minute lifetime; provider-side encryption is requested with SSE-S3 by default or SSE-KMS when configured. The MinIO service is optional and is not enabled by the default stack.

For production, terminate HTTPS at a trusted reverse proxy, set `ENVIRONMENT=production`, and use exact HTTPS `ALLOWED_ORIGINS`. Configure external PostgreSQL with certificate validation (for example, `sslmode=verify-full` and a trusted CA file); never disable TLS verification. The local Compose PostgreSQL and MinIO services are not production deployment templates. Keep object-storage and database credentials in deployment secret management, enable a reachable malware scanner, and verify provider-side encryption, access policies, lifecycle retention, and TLS in the target environment.

### Windows: HTTPS and malware scanning

The Compose stack serves HTTP internally; it does not issue or terminate TLS certificates. On a Windows host, install and configure a trusted reverse proxy such as IIS with URL Rewrite/ARR, bind the site to a valid TLS certificate, and proxy requests to `http://127.0.0.1:3000`. The API remains on `http://127.0.0.1:8000` for local health checks; do not publish it through the public proxy. The Compose host bindings default to loopback. Keep them there for a same-host proxy; if a proxy must run on another machine, bind only to a private interface and use Windows Firewall to permit only that proxy. Do not expose the HTTP ports directly to the internet.

In the ignored root `.env`, set `ENVIRONMENT=production` and set `ALLOWED_ORIGINS` to the exact HTTPS origin, for example `["https://review.example.com"]`; retain the internal `ARTICOG_API_URL=http://api:8000` when using the Compose website. Configure certificate renewal and confirm the browser sees a trusted certificate and the session cookie is Secure. Never put private keys or production secrets in tracked files.

For Docker Desktop on Windows, if an approved ClamAV daemon is reachable on the Windows host, the API and worker containers can reach it as `host.docker.internal`; for a separate private scanner host, set that host's private DNS name or address instead. Configure the ignored `.env` with:

```text
MALWARE_SCAN_ENABLED=true
MALWARE_SCANNER=clamav
CLAMAV_HOST=host.docker.internal
CLAMAV_PORT=3310
CLAMAV_TIMEOUT_SECONDS=30
```

The daemon must accept ClamAV's TCP INSTREAM protocol and its stream-size limit must cover configured upload limits. Configure the daemon to listen on an interface reachable from Docker Desktop, then restrict the Windows Firewall rule to the private Docker/host network; clamd's TCP protocol is not encrypted or authenticated, so never expose it publicly. After changing `.env`, recreate the API and worker with `docker compose up -d --force-recreate api worker`. Check connectivity from the API container with `docker compose exec api python -c "import os,socket; socket.create_connection((os.environ['CLAMAV_HOST'], int(os.environ['CLAMAV_PORT'])), timeout=3).close()"`. An unavailable scanner blocks uploads rather than treating them as clean; S3 uploads also require scanning to be enabled. For a remote or production deployment, use a scanner endpoint on a protected private network and verify its firewall, capacity, and operational monitoring.

## Troubleshooting sign-in

- **`.env.local` is missing:** From the project root, run `Copy-Item .env.example .env.local`. Confirm `ARTICOG_API_URL=http://127.0.0.1:8000`, then restart `npm run dev`.
- **The backend is not running:** Start it from `backend` with `uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`.
- **The database has not been initialized:** From `backend`, run `python -m app.db.init_db`.
- **No user account has been created:** From `backend`, run `python -m app.cli create-user --workspace-id local-workspace --email admin@example.com --name "Workspace Admin" --role admin`. The command prompts for a password; there is no public signup.
- **`ASSET_SIGNING_SECRET` is unset:** Set a unique secret of at least 32 characters in `backend/.env`, then restart the backend. Do not copy example secrets into shared or production environments.
- **The login page says the service cannot be reached:** Confirm the backend is listening at the `ARTICOG_API_URL` in `.env.local`, and restart the frontend after changing that value. In development, the server logs a one-line warning when configuration is absent or the backend health endpoint cannot be reached.

## Configuration and implementation notes

- Accounts use scrypt-hashed passwords and opaque, server-stored session tokens in HttpOnly cookies. Failed logins are limited to five per email over 15 minutes. There is no public signup; provision accounts with `python -m app.cli create-user`.
- Roles are `admin`, `producer`, `creative_director`, `editor`, `marketer`, `qc_lead`, `legal_reviewer`, and `client`. The permission matrix is in `backend/app/core/permissions.py`; only creative directors and admins can approve, and only admins manage retention and manual deletion.
- Backend uploads are stored privately under `PRIVATE_STORAGE_DIR`. Asset routes require a user session; signed URLs remain short-lived.
- Project media defaults to 30-day retention. Admins can configure 1–3650 days per project. Run `python -m app.cli purge-expired-assets` to preview expired files and add `--apply` to delete them. The daily Celery Beat task applies configured retention automatically; active reviews are skipped. Admin manual deletion requires the exact project name and writes an audit log.
- `python -m app.db.init_db` runs Alembic migrations for SQLite and PostgreSQL. Recognized unversioned SQLite databases are upgraded additively without resetting rows; back up before upgrading. To retain access to old workspace data, provision a user with the same workspace ID previously used by that data.
- Technical-check thresholds are pilot values. Production object-storage implementation, malware-scanner deployment, TLS termination, and migration operations need environment-specific verification.

Backend setup, API routes, environment variables, and integration limitations are documented in [backend/README.md](./backend/README.md). UI tokens and interaction guidance are in [docs/DESIGN_SYSTEM.md](./docs/DESIGN_SYSTEM.md).
