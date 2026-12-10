# Articog Creative Intelligence — UI Starter

A professional Next.js starter for the Articog purpose-aware video review product. The visual system is derived from the supplied Articog website v2 source: **Sora** typography, near-black canvas, white foreground/accent, restrained neutral borders, compact uppercase labels, and rounded components.

## Included
- Responsive dark workspace shell with session-based dashboard metrics and empty states
- New review wizard: video type → objective/context → video/references → confirmation
- MVP modes: Meta Ad and Brand Film
- Recent/all reviews lists with clickable, session-only review details
- Projects/settings placeholders
- FastAPI service scaffold and environment variable template
- Design system tokens and implementation notes

## Run frontend
Requires Node.js 20.9+ (recommended current LTS).

```bash
npm install
npm run dev
```
Open http://localhost:3000.

## Run API scaffold (optional)
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

## Important implementation status
This is a UI and architecture starter, **not a completed AI video analysis engine**. The dashboard starts with no seeded reviews: total and ready counts are based only on review entries created during the current browser session, while processing-dependent metrics remain unavailable. The browser wizard validates required fields and can create a local review metadata entry with an `On Hold` status. It does not upload the video, run FFmpeg, call Gemini, persist projects, calculate a score, or produce findings. Connect private upload storage, authentication, async jobs, FFmpeg/ffprobe, scene extraction, transcription/OCR, a provider adapter, validated structured outputs, evidence timestamps, deduplication, PostgreSQL persistence and PDF export before production use.

## Design system
See `docs/DESIGN_SYSTEM.md`. Keep the token values centralized in `app/globals.css`; avoid one-off radii, shadows, colours or spacing values.

## Product scope
Version 1 should focus on short-form reviews for Meta Ads and Brand Films. Add other profiles after the shared pipeline works. Film mode, prediction/virality features, automatic editing, payments and public signup are intentionally outside this starter.
