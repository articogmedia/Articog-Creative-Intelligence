# Articog Creative Intelligence

Articog is a video-review workspace for Meta Ads and Brand Films. The Next.js app provides project setup, review details, findings and evidence, reviewer decisions, label/rights checks, report exports, and video-version history. FastAPI provides workspace-scoped storage and review APIs.

## What reviews do

- Uploaded videos are validated with ffprobe. Background review jobs run deterministic technical checks for metadata, black/frozen frames, silence, and loudness.
- When `GEMINI_API_KEY` is configured, the worker runs separate checks for characters, product/brand, objects, hands/contact, place/light, and visible text using selected timestamped frames and relevant uploaded references. It extracts approved-script text from TXT, DOCX, and PDF files. Missing references are reported as not verified; files are treated as data, and size-limited. A failed focused check does not discard findings from successful checks.
- Creative Effectiveness sends the complete video, including audio, to Gemini via the Files API. Meta Ads and Brand Films are assessed against the weighted criteria in sections 4.1 and 4.6, with 0-4 ratings, timestamp evidence, suggested fixes, score, and coverage. Brand Film emotion and craft receive AI questions and timestamped moments for creative-director marks. Missing criteria stay out of the score and lower coverage; a missing required check blocks ready status. Meta Ad stop/hold flags and must-fix findings take precedence over a score. A score is never approval.
- AI-label guidance uses the project's territory, selected AI-generated components, and label/rights checklist to show "likely needed," "check needed," or "not indicated" with a reason for India ASCI, India IT Rules, New York, California, and US FTC considerations. California's reported 1 Jan 2027 item is explicitly unconfirmed. This is not legal advice; counsel must confirm applicability.
- Attention risk is presented as qualitative, time-coded notes on hook timing, information density, repetitive beats, payoff, and share/rewatch chances. It does not produce a virality score, probability, or view prediction.
- Findings include evidence and suggested fixes. Reviewers can accept, reject, or mark findings intentional; rejected and intentional findings require a reason and are excluded from must-fix totals.
- Uploading a revised video keeps it in the same project, creates a new version, and can start a new review job. Version history and comparisons are available in Review Details.

The app does not provide legal advice or approve videos. A completed review is not an approval; human review remains required. AI-label guidance is informational only and counsel must confirm legal applicability.

## Run locally

Requires Node.js 20.9+, Python 3.11+, and FFmpeg/ffprobe. Redis is required for asynchronous Celery jobs.

1. Copy the root `.env.example` to `.env.local`. Set `ARTICOG_API_TOKEN` to the same token mapped to a workspace in `backend/.env`.
2. In a backend terminal:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
# Configure ARTICOG_API_TOKENS_JSON and ASSET_SIGNING_SECRET in backend/.env.
python -m app.db.init_db
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

For asynchronous checks, set `REDIS_URL` and run the worker from `backend`:

```powershell
celery -A app.services.jobs.tasks.celery_app worker --loglevel=INFO --pool=solo
```

Set `GEMINI_API_KEY` in `backend/.env` to enable visual and creative-effectiveness review. The key stays in the backend process. Configure `GEMINI_MODEL`, request timeouts, and Files API upload/processing timeouts as needed.

3. In a second terminal at the project root:

```powershell
npm install
npm run dev
```

Open http://localhost:3000. FastAPI health and OpenAPI docs are at http://127.0.0.1:8000/health and http://127.0.0.1:8000/docs.

## Configuration and implementation notes

- The Next.js server-side proxy holds `ARTICOG_API_TOKEN`; do not expose it through a `NEXT_PUBLIC_` variable.
- Backend uploads are stored privately under `PRIVATE_STORAGE_DIR`. The API uses workspace-scoped bearer tokens and signed asset URLs.
- `python -m app.db.init_db` preserves existing local SQLite project/job data and applies the local technical-findings migration. It is not a substitute for reviewed production migrations.
- Technical-check thresholds are pilot values. Production identity/OIDC, object storage, malware scanning, retention automation, and deployment migrations need further work.

Backend setup, API routes, environment variables, and integration limitations are documented in [backend/README.md](./backend/README.md). UI tokens and interaction guidance are in [docs/DESIGN_SYSTEM.md](./docs/DESIGN_SYSTEM.md).
