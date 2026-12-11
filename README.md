# Articog Creative Intelligence — UI Starter

A professional Next.js starter for the Articog purpose-aware video review product. The visual system is derived from the supplied Articog website v2 source: **Sora** typography, near-black canvas, white foreground/accent, restrained neutral borders, compact uppercase labels, and rounded components.

## Included
- Responsive dark workspace shell with workspace-backed project summaries and empty states
- New review workflow: video type → objective/context → categorized asset upload → review summary
- MVP modes: Meta Ad and Brand Film
- Typed frontend API client and server-side proxy to FastAPI
- Workspace-scoped FastAPI contracts, private upload storage, SQLAlchemy models and Celery-backed technical review jobs
- Projects/settings placeholders
- Design system tokens and implementation notes

## Run locally
Requires Node.js 20.9+ and Python 3.11+.

1. Copy the root `.env.example` to `.env.local`. Set `ARTICOG_API_TOKEN` to the same long random token that will be mapped to a workspace in `backend/.env`.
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

3. In a second terminal at the project root:

```powershell
npm install
npm run dev
```
Open http://localhost:3000. FastAPI health and OpenAPI docs are at http://127.0.0.1:8000/health and http://127.0.0.1:8000/docs.

For asynchronous technical checks, configure `REDIS_URL` and run the Celery worker from `backend`. Jobs use FFmpeg/ffprobe to measure metadata, black/frozen frames, silence, loudness and true peak. The editable thresholds are pilot values; Gemini and creative evaluation remain disconnected.

## Important implementation status
This is **not a completed AI video analysis product**. Deterministic technical checks now run as asynchronous jobs and persist measured findings with timestamped evidence. The UI shows job progress, incomplete checks, measured findings and suggested fixes; a completed job is not an approval. Checks that cannot run are marked incomplete, and no AI findings are generated. FFmpeg/ffprobe and Redis are required for worker processing. Gemini has a server-side adapter but is not called by this pipeline. Use production identity/OIDC, private object storage, retention policy, and reviewed deployment migrations before production use.

Backend dependencies, API routes, environment variables, tests and integration limitations are documented in [backend/README.md](./backend/README.md).

## Design system
See `docs/DESIGN_SYSTEM.md`. Keep the token values centralized in `app/globals.css`; avoid one-off radii, shadows, colours or spacing values.

## Product scope
Version 1 should focus on short-form reviews for Meta Ads and Brand Films. Add other profiles after the shared pipeline works. Film mode, prediction/virality features, automatic editing, payments and public signup are intentionally outside this starter.
