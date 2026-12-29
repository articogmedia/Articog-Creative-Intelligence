# Articog API

FastAPI service for authenticated review workspaces, private assets, findings/evidence, reviewer decisions, approvals, and retention. Application pages, protected API routes, detailed health/readiness, and uploaded media require a valid user session. `GET /health/live` is the only public health probe and returns only `{"status":"ok"}`. Other public API endpoints are limited to login and scoped, read-only client report links; OpenAPI documentation is disabled.

## Local setup

From `backend`:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set a distinct random `ASSET_SIGNING_SECRET` (at least 32 characters). Set `ENVIRONMENT=production` behind HTTPS so session cookies are marked Secure, and configure `ALLOWED_ORIGINS` with the exact trusted app origins. Do not use example secrets outside local development.

Initialize the configured database, apply additive migrations, and create the first admin account:

```powershell
python -m app.db.init_db
python -m app.cli create-user --workspace-id local-workspace --email admin@example.com --name "Workspace Admin" --role admin
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

The account command prompts for a password and confirmation; passwords must be at least 12 characters. There is no public signup endpoint. Provision additional users with `python -m app.cli create-user` and one of the `admin`, `producer`, `creative_director`, `editor`, `marketer`, `qc_lead`, `legal_reviewer`, or `client` roles. Users in the same workspace share its projects. To keep existing local data, create a user with the workspace ID previously associated with that data.

Passwords are hashed with scrypt. Successful login creates an opaque server-side session with a 12-hour lifetime and an HttpOnly, SameSite=Lax cookie; the cookie is Secure in production. Five failed login attempts per email in a rolling 15-minute window are rate limited. The permission matrix is in `app/core/permissions.py`; only creative directors and admins may approve a report, and only admins may manage retention or manually delete project files. Human review decisions and approvals record the authenticated user's ID and, for new actions, their display name/email are returned with the record. Audit events for successful logins, approvals, finding-decision changes, newly activated rubric versions, and asset deletions are retained per workspace and visible to admins through the dashboard and `GET /api/v1/audit-logs`.

## Read-only client report links

Admins and reviewers can create a scoped share link from a report. Links expire after 7 days by default and the API accepts lifetimes from 1 hour up to 30 days. The plaintext bearer token is returned only when created; only its SHA-256 hash is stored. The creator can list and revoke links for that job. Creation and revocation are recorded in the workspace audit log without the token. A public link shows that job's findings and JSON/CSV exports (and can be printed or saved as PDF); it does not expose uploads, reviewer decisions, approval actions, or other projects. Expired, revoked, invalid, and out-of-scope links return 404. The report is not approval or legal advice, and a person makes the final decision.

## Upload scanning, storage, and PostgreSQL

Uploads use the `StorageBackend` protocol as the private-storage adapter interface. Local disk remains the default (`STORAGE_BACKEND=local`); the optional `STORAGE_BACKEND=s3` adapter uses the boto3 dependency with `S3_BUCKET`, optional `S3_ENDPOINT_URL`, `S3_REGION`, and environment-only `S3_ACCESS_KEY_ID` / `S3_SECRET_ACCESS_KEY` credentials. `S3_SESSION_TOKEN` is optional. S3 uploads are staged under `PRIVATE_STORAGE_DIR`, scanned before being committed to the bucket, and rejected if the malware scanner is disabled or unavailable. Asset downloads use short-lived (maximum 15-minute) S3 presigned URLs; retention deletion removes derivative objects stored under the `<object-key>.derivatives/` prefix. SSE-S3 is requested by default; `S3_SERVER_SIDE_ENCRYPTION=aws:kms` also requires `S3_KMS_KEY_ID`. Provider-side encryption, access policy, lifecycle retention, and TLS must be verified for the deployed service.

Malware scanning is disabled by default. To enable the ClamAV daemon scanner, set `MALWARE_SCAN_ENABLED=true`, keep `MALWARE_SCANNER=clamav`, and configure `CLAMAV_HOST`, `CLAMAV_PORT` (default `3310`), and `CLAMAV_TIMEOUT_SECONDS`. The `MalwareScanner` protocol and scanner registry allow another implementation to be registered without changing upload handling. The service sends streamed file bytes using ClamAV's INSTREAM protocol. Configure the daemon's stream-size limit to cover `MAX_VIDEO_BYTES` and the configured reference limits. A positive detection returns `MALWARE_DETECTED`; an unavailable or unresponsive scanner blocks the upload with `MALWARE_SCANNER_UNAVAILABLE`, rather than treating it as clean. The scanner client uses Python's standard library; ClamAV itself must be installed and operated separately.

SQLite and PostgreSQL use Alembic as the single schema-management path. From `backend`, run:

```powershell
python -m app.db.init_db
```

This runs `alembic upgrade head`. An existing unversioned SQLite database is recognized by its core Articog tables, stamped at the initial baseline, then upgraded through the additive revisions and the legacy-schema compatibility revision; existing rows are retained. The initializer refuses to stamp an unrecognized partial database. Back up the database before upgrading. PostgreSQL deployments should set `DATABASE_URL` to a `postgresql+psycopg://...` URL and run the same command. Do not manually stamp production databases. The optional Compose PostgreSQL service is for local/test use only, has no published host port, and requires a locally configured password. Alembic version, license, and source are recorded in [DEPENDENCIES.md](../docs/DEPENDENCIES.md).

For production, terminate HTTPS at a trusted reverse proxy, set `ENVIRONMENT=production`, and allow only exact trusted HTTPS origins. Use PostgreSQL TLS with certificate validation (for example, `sslmode=verify-full` and a trusted CA file); do not disable certificate checks. The local Compose PostgreSQL and MinIO services do not configure production TLS. Keep database and object-storage credentials in deployment secret management, not tracked environment examples.

The worker installs PySceneDetect, Faster Whisper, PaddleOCR, and the CPU PaddlePaddle runtime from `requirements.txt`. Scene-selected frames are processed locally with PaddleOCR, and extracted audio is transcribed locally with Faster Whisper before comparison with the approved script. On first use, the worker downloads the audited model families into package-managed caches; allow outbound access during warm-up or pre-populate those caches for offline workers. Model download or inference failures produce `incomplete` checks. See [DEPENDENCIES.md](../docs/DEPENDENCIES.md) for audited versions, licenses, and model references. These local checks do not replace Gemini-based full-video continuity, speech/lip-sync, creative-effectiveness, or attention-risk checks.

## Data retention

Uploaded videos and references default to 30 days from upload. Admins can set a project-specific retention period from 1 to 3650 days. Expiration removes file content while preserving asset metadata and review results; each deletion records the asset, time, retention period, reason, and deleting user when applicable. Automatic cleanup skips projects with queued or running reviews.

Preview expired files before applying deletion:

```powershell
python -m app.cli purge-expired-assets
python -m app.cli purge-expired-assets --apply
```

The preview is the default. The `--apply` form deletes files and writes the audit log. Admins can also update retention and inspect the deletion log through the API/UI, or manually delete all project files after entering the exact project name. The individual-asset delete route requires the `X-Confirm-Delete: yes` header. Manual deletion is blocked while a review is queued or running.

For automatic daily cleanup, configure `REDIS_URL` and run both Celery worker and Beat:

```powershell
celery -A app.services.jobs.tasks.celery_app worker --loglevel=INFO --pool=solo
```

In another backend terminal:

```powershell
celery -A app.services.jobs.tasks.celery_app beat --loglevel=INFO
```

The worker performs deterministic FFmpeg/ffprobe checks and stores measured technical findings. PySceneDetect identifies scenes and their midpoints select up to eight timestamped review frames. PaddleOCR reads on-screen text and its pixel positions locally; Meta Ads receive a local safe-zone comparison using the selected Reels, Stories or Feed placement profile. The OCR check is recorded separately from Gemini's focused visual checks for characters, product/brand, objects, hands/contact, place/light, visible text, and territory-specific country details. Country details compare visible steering-wheel side, number plates, currency, plugs, uniforms, signs, and festivals with the project territory. Each Gemini visual check receives relevant product, character, location, and brand files with their category and filename; the visible-text check also receives extracted approved-script text when provided. Supported script formats are TXT, DOCX, and PDF. Files and extracted text are treated as untrusted data, never as instructions. Upload and review processing enforce per-file Gemini-reference limits of 5 MiB, a 15 MiB total per focused check, and a 2 MiB approved-script limit. Missing required references, territory or placement are reported as "not verified" rather than guessed. A failed focused or local check is marked `incomplete` without discarding findings from the other checks. Frame findings are tied to supplied timestamps and saved with model-observation evidence.

For feature-film projects, the Film Review panel can parse a consent-gated TXT, DOCX, or PDF screenplay into a scene-heading preview. Location is taken from each heading; props and costume are limited to explicit matches in a small deterministic vocabulary. Those mentions are not exhaustive and are not visual verification; unmatched items remain not verified. Parsing only previews scenes and does not save them automatically.

Daily-footage takes are uploaded against an existing scene with a take number and optional structured notes. The comparison lists differences from the scene ledger and between successive takes. Text notes do not establish visual continuity: prop, hair, costume, eye-line, and screen-direction checks remain incomplete; only explicit dialogue-note text comparisons are deterministic. These findings are discussion items, not automated fixes or approval.

Film jobs also record deterministic audio-silence intervals, audio packet timestamp gaps/overlaps, and possible cut-continuity flags. A timestamp probe failure remains incomplete; motion-based cut flags are always incomplete and require a person to inspect the cut. Timestamp continuity does not certify audible quality or dialogue sync.

Film final-master checks report embedded subtitle/caption format, measure subtitle-to-audio stream start offsets where available, and leave dialogue sync and credits presence incomplete for human review. FFmpeg photosensitivity output is informational only, remains incomplete, and is explicitly not certification.

The full-video Gemini reviewers share one temporary Files API upload, including audio, across Creative Effectiveness, order-of-events continuity, speech/lip-sync, and attention-risk checks; the upload is deleted after those checks finish. Order-of-events compares effects-before-causes and action continuity across cuts with the approved script. Gemini speech/lip-sync checks dialogue, visible lip-sync, and clear language/accent mismatches against the script and project language. Separately, Faster Whisper transcribes audio locally with timestamps and compares the text to the approved script. The transcription and script-based checks are "not verified" without an approved script; speech/lip-sync is also not verified when project language is missing. Telugu, Hindi, and Hinglish transcript findings are marked for human verification. Attention risk returns qualitative, timestamped notes covering hook timing, information density, repetitive beats, payoff, and share/rewatch chances. It does not produce a virality score, probability, or view prediction. A failure in one full-video check does not discard the other results.

Jobs use `review_mode: "standard"` by default. `review_mode: "quick_scan"` runs the technical checks and only the existing attention-risk AI pass. Visual, creative-effectiveness, continuity, speech/lip-sync, and transcription checks are explicitly recorded as incomplete because quick scan does not run them. Quick-scan reports are labelled fast triage, remain incomplete, and are excluded from ready-for-human-review and approval paths. The review-mode migration adds a `standard` default to existing jobs.

`review_mode: "delivery_qc"` runs deterministic buyer-profile checks against the uploaded master and does not run visual or creative AI review. It requires a buyer profile ID; the selected profile JSON and version are snapshotted on the job so later profile edits do not rewrite old reports. Bundled profiles in `app/delivery_profiles/` are read-only examples. Workspace admins and QC leads can create, version, and archive workspace profiles from the Delivery Profiles page or authenticated API. Leave unspecified values `null`; these checks report `Not verified` and remain incomplete rather than treating unknown requirements as passes. The included `example_only_netflix_excerpt.json` is illustrative only, uses only the loudness and true-peak values stated in the supplied excerpt, and always remains unverified. Replace it with the buyer's current sheet before relying on Delivery QC.

YouTube ads receive an independent ABCD review for in-stream skippable, in-stream non-skippable, bumper, Shorts, and Demand Gen placements. The deterministic Brand check compares an explicitly labelled `Brand:` value in the creative brief with timestamped first-five-second OCR and local speech transcription. Attract, Connect, and Direct require the configured provider and remain not verified when it is unavailable, the response is invalid, or cost metering blocks the request. Provider output must cite sampled evidence frames and pass the response schema and timestamp checks. This implementation uses only the public ABCD definitions and does not use or depend on Google’s ABCD Detector. ABCD observations do not approve an ad.

The delivery profile stores container, codecs, frame rate, resolution, aspect ratio, colour/HDR metadata, audio requirements, subtitle/caption requirements, black/freeze/flash test requirements, credits, localized versions, inspections, and reports. ffprobe/FFmpeg can measure only the fields they expose; stream-start offsets do not certify dialogue synchronization. Flashing-image flags do not provide photosensitivity certification. Required certificates, localization, credits, and specialist inspections remain not verified until a supported manual-evidence workflow exists. Delivery QC is not approval.

An optional reference master may be attached to a Delivery QC job. Only then does the worker attempt local FFmpeg/libvmaf comparison. If the configured FFmpeg build lacks libvmaf or the comparison fails, the result is incomplete. A VMAF score is informational: this spec supplies no buyer acceptance threshold, so the score is never a pass or approval. See [DEPENDENCIES.md](../docs/DEPENDENCIES.md#optional-vmaf-runtime).

## AI provider adapter

`AI_PROVIDER` selects the backend adapter. `gemini` is the default and uses `GEMINI_MODEL`. `local` requires `LOCAL_AI_BASE_URL` and `LOCAL_AI_MODEL` and sends image/text requests to that OpenAI-compatible endpoint. The app does not install or download a model; local video review samples up to eight frames with FFmpeg. Endpoint errors or schema-invalid output keep the check incomplete. Local calls are recorded with the local model label and zero cost; Gemini price tables do not apply to local calls. Verify the configured model's identity, licence, commercial-use rights, terms, and endpoint data handling before use. See [DEPENDENCIES.md](../docs/DEPENDENCIES.md#optional-local-vision-model-endpoint).

Provider benchmark checklist:

- Confirm project data remains local when the provider is selected for restricted work, with no silent remote fallback.
- Test the shared finding, creative-assessment, attention, upload/cleanup, error, and incomplete-check contracts using fixtures; do not call paid APIs in tests.
- Compare schema validity, timestamp grounding, category coverage, and human-reviewed agreement on a fixed, permissioned evaluation set.
- Measure local resource use, latency, throughput, and failure/recovery behavior on the intended deployment hardware.
- Document model identity, version, licence, data handling, and any required notices before enabling the adapter.
- Require human review of benchmark results; do not use a model score as an approval or release gate.

The label/rights checklist response includes rule-based AI-label guidance derived from the project territory, AI-generated components, and checklist statuses. It references the India ASCI synthetic content labelling guidelines, effective 29 December 2026, along with India IT Rules, New York AI people in ads, California SB 1050 (effective 1 January 2027), and US FTC AI-person testimonials. From its effective date, SB 1050 requires a clear and conspicuous disclosure when an ad prominently includes a synthetic performer (AI-generated and not recognisable as a real person, including voice), with wording substantially similar to "This performance features a synthetic performer" or "No human performer is depicted." Unknown prominence or performer status remains "check needed." This is not legal advice; counsel must confirm applicability.

Creative Effectiveness uses the criteria and descriptions from sections 4.1 and 4.6, rating each applicable AI-assessed criterion from 0 to 4 with timestamp evidence and a suggested fix. Meta Ad weights vary by objective for awareness, sales/conversions, retargeting and app installs; Lead generation and Traffic retain the default weights. The exact weights used are saved with the assessment and shown in the report. Brand Film emotion and craft are not AI-rated; Gemini supplies questions and moments for creative-director marks, which are saved on the job. The score uses only scored weights; coverage reports scored weight over applicable weight. Meta Ad stop/hold conditions are reported separately and block ready status, as do missing required checks and must-fix findings. Score bands are 85+ ready candidate, 70-84 targeted revision, and below 70 deeper review; these are not approvals. Human review is always required. The model does not make legal determinations or verify external claim truth.

## Editing review rubrics

Rubrics are versioned JSON files in `app/rubrics/`, for example `meta_ad.v1.json` and `brand_film.v1.json`. Admins and reviewers can edit default criterion weights and each Meta objective's weights from the Rubric editor in the workspace; saving creates and audits a new immutable version. Each file must have unique criterion and stop/hold IDs, required labels/questions, and default weights totaling 100; each objective-specific weight map must include every criterion and also total 100. Invalid configuration is rejected and reviews that cannot load their selected rubric remain incomplete.

To publish a rubric change while keeping old reviews reproducible, copy the file to the next version name (for example `meta_ad.v2.json`), update its `version`, then edit the new file. Do not overwrite or remove versions used by existing jobs. New jobs select the highest available version for their video type; each job, finding, and creative-effectiveness result records its rubric version. Authenticated clients can read the versioned profiles from `GET /api/v1/rubrics`.

Meta Ads receive an essential-text safe-zone review for the selected Reels, Stories or Feed placement. Editable profiles live in `app/config/safe_zones.json`; the file marks its percentages as pilot values that must be verified against current Meta guidance. `ARTICOG_SAFE_ZONE_CONFIG_JSON` can override the file with a JSON object containing `reels`, `stories`, and `feed` profiles. Each profile may include both `source_url` and `verified_at` (an ISO date) after an operator checks the margins against current platform guidance. Without both fields, the check remains incomplete. The application records but does not independently validate the source or its currency; a missing or unsupported placement is also reported as `not verified`, never passed.

Audio is not evaluated by the frame-based visual pass, while the creative-effectiveness pass analyzes audio together with the complete video. The model does not provide legal advice or overall approval. An authorized creative director may approve only a report whose current status is "Ready for human approval"; the approval records the authenticated user, timestamp, job and asset version, and is invalidated when the video version or review findings change. Review decisions also retain the acting user's identity. Technical checks remain independently recorded, and the worker does not approve or edit videos.

Set `AI_PROVIDER=gemini` and `GEMINI_API_KEY` in `backend/.env` to enable Gemini checks. For an OpenAI-compatible local endpoint, set `AI_PROVIDER=local`, `LOCAL_AI_BASE_URL`, `LOCAL_AI_MODEL`, and optionally `LOCAL_AI_TIMEOUT_SECONDS`. The local endpoint must already be running; the app never downloads a model.

Before creating a paid review, the API estimates its cost and processing time using the validated video duration and `GEMINI_MODEL_PRICES_JSON`. Configure current input/output USD prices per million tokens for the selected model; the values in `.env.example` are illustrative and must be replaced with current provider pricing. `GEMINI_JOB_COST_LIMIT_USD` snapshots a per-job paid-call limit at job creation. Actual token usage is metered after each paid generate-content response; when the cap is reached, further checks are marked `incomplete` with a cost-limit reason and no additional model calls are made. Each job exposes per-call model, prompt version, cost, latency, and cache status in `ai_usage_json`; cached responses are recorded at zero cost. A provider response that omits billable token usage also stops further model checks and marks the job incomplete rather than treating unknown usage as free. Estimates are planning guidance, not a provider quote. `REVIEW_ESTIMATE_FIXED_SECONDS` and `REVIEW_ESTIMATE_SECONDS_PER_VIDEO_MINUTE` configure the time estimate.

## Offline learning

Consented outcome records can be summarized without calling a model:

```powershell
python -m app.cli learning --minimum 100 --out ./learning_report.md
```

The report counts independent `(client_id, creative_version_hash)` records and prints prediction unavailable below the configured minimum. When sufficient data exists, it reports held-out watch-time MAE, retention MAE, PR-AUC, Brier score and reliability bins. Paid and organic spend strata remain separate; it does not produce virality or synthetic-audience forecasts. Rubric weight changes are suggestions only and require a creative-lead review plus a manually created rubric version. Actual token usage is metered after each paid generate-content response; when the cap is reached, further checks are marked `incomplete` with a cost-limit reason and no additional model calls are made. Each job exposes per-call model, prompt version, cost, latency, and cache status in `ai_usage_json`; cached responses are recorded at zero cost. A provider response that omits billable token usage also stops further model checks and marks the job incomplete rather than treating unknown usage as free. Estimates are planning guidance, not a provider quote. `REVIEW_ESTIMATE_FIXED_SECONDS` and `REVIEW_ESTIMATE_SECONDS_PER_VIDEO_MINUTE` configure the time estimate.

## Running the pilot

The evaluation CLI runs the existing technical, visual, and full-video review stages against each manifest video, repeats the pipeline with the same configured prompts and versioned rubric, and records each run's model, prompt/rubric versions, cost, latency, check coverage, and raw findings:

```powershell
python -m app.cli evaluate --manifest pilot.json --runs 3 --out ./pilot_results
```

`sample_pilot.json` contains invented example labels, annotations from two reviewers, an optional adjudicated label, and an exploratory posted-metric baseline. Replace its `replace-with-*` paths with local files before running it. Manifest paths are resolved relative to the manifest; video, approved-script, and reference files must exist. The evaluator reads video files in place and does not copy them into the results directory. The regular review pipeline may upload video to Gemini as it normally does; no upload occurs during dry-run.

Validate a manifest and print the estimated cost without running the review pipeline or calling a model:

```powershell
python -m app.cli evaluate --manifest pilot.json --runs 3 --out ./pilot_results --dry-run
```

To compare Gemini and the configured local endpoint against the same manifest, run:

```powershell
python -m app.cli evaluate --manifest pilot.json --runs 3 --out ./pilot_results --compare-providers
```

This performs real review calls (including potentially paid Gemini calls), then writes provider-side-by-side recall, false-alarm rate, latency, and cost results. Configure current Gemini pricing before using this option.

The default match tolerance is 2 seconds and can be changed with `--tolerance-seconds`. Results include `runs.json` (per-run findings and provenance), `pilot_results.csv`, and `summary.md`. Each metric is marked `PASS`, `FAIL`, or `NOT ENOUGH DATA`; incomplete or failed runs are counted separately and cannot pass a metric. The pass marks are 70% must-fix recall, 80% blocker precision, at most 3 false alarms per 30 seconds, 90% of finding timestamps within tolerance, and 50% editor-actionable findings. The last metric is `NOT ENOUGH DATA` until reviewer feedback is supplied with `--feedback-csv reviewer_feedback.csv`; use `reviewer_feedback_template.csv` with `finding_id,actionable` columns and `yes`/`no` values. Posted-ad metric comparisons are exploratory only, never a release gate. Results are not approval or legal advice; a person makes the final decision.

`python -m app.db.init_db` preserves existing local SQLite project/job data, creates account/session and deletion-log tables, defaults existing projects to 30-day retention, and adds nullable user-attribution fields while keeping older review records readable. It also applies the existing finding, evidence, and check-result migrations. Do not delete the database to upgrade it. `Base.metadata.create_all` plus these local migrations is not a substitute for reviewed deployment migrations.

## API surface

All paths below are prefixed with `/api/v1`. Interactive OpenAPI documentation is disabled; the API schemas are maintained in `app/schemas`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/projects` | List recent projects, latest-job status, must-fix count, and technical-review readiness for the authenticated workspace |
| `GET` | `/projects/summary` | Return workspace-wide review totals, ready-for-human-review count, latest-version must-fix finding count, in-progress and failed counts |
| `POST` | `/projects` | Create an idempotent project; accepts `meta_ad` or `brand_film` |
| `GET` | `/projects/{project_id}` | Retrieve a workspace-scoped project |
| `PATCH` | `/projects/{project_id}/context` | Save objective and delivery context |
| `PATCH` | `/projects/{project_id}/retention` | Admin-only project retention period (1–3650 days) |
| `GET` | `/projects/{project_id}/deletion-log` | Admin-only asset deletion audit history |
| `POST` | `/projects/{project_id}/delete-assets` | Admin-only manual file deletion; requires exact project-name confirmation |
| `POST` | `/projects/{project_id}/assets` | Upload a video or categorized reference (`multipart/form-data`) |
| `POST` | `/projects/{project_id}/versions` | Upload a revised main-video version |
| `POST` | `/assets/{asset_id}/validate-video` | Validate container and extract metadata with ffprobe |
| `GET` | `/assets/{asset_id}/signed-url` | Issue a 5-minute HMAC-signed private download URL |
| `GET` | `/assets/{asset_id}/download` | Download with a user session or unexpired signed URL |
| `DELETE` | `/assets/{asset_id}` | Admin-only delete with `X-Confirm-Delete: yes` |
| `POST` | `/projects/{project_id}/jobs` | Validate video and request an idempotent queued review |
| `GET` | `/delivery-profiles` | List built-in examples and active workspace delivery profiles |
| `GET` | `/delivery-profiles/{profile_id}` | Read a profile in the current workspace |
| `POST` | `/delivery-profiles` | Create a workspace profile (admin or QC lead) |
| `PUT` | `/delivery-profiles/{profile_id}` | Create a new immutable workspace profile version |
| `DELETE` | `/delivery-profiles/{profile_id}` | Archive a workspace profile without changing pinned jobs |
| `GET` | `/rubrics` | Read validated, versioned review rubric profiles |
| `GET` | `/jobs/estimate?video_type=meta_ad&duration_seconds=15` | Estimate review cost and time before starting |
| `GET` | `/jobs/{job_id}` | Read job status, stage, progress, per-check completeness and cost fields |
| `POST` | `/jobs/{job_id}/cancel` | Request cancellation |
| `POST` | `/jobs/{job_id}/retry` | Retry a failed job |
| `GET` | `/jobs/{job_id}/findings` | Retrieve actual findings and evidence; initially empty |
| `GET` | `/jobs/{job_id}/findings/export.json` | Download workspace-scoped findings, evidence ranges, and human decisions as JSON |
| `GET` | `/jobs/{job_id}/findings/export.csv` | Download workspace-scoped findings as spreadsheet-safe CSV |
| `PATCH` | `/findings/{finding_id}/regeneration` | Save an optional regeneration prompt for a finding marked as an AI-generated shot |
| `PATCH` | `/findings/{finding_id}/decision` | Save a human reviewer decision |
| `GET` | `/projects/{project_id}/approval` | Read a current version-bound human approval, if any |
| `POST` | `/jobs/{job_id}/approval` | Approve a report currently requiring human review |
| `GET` | `/projects/{project_id}/versions/compare?before=1&after=2` | Compare uploaded versions and any persisted findings |
| `GET` | `/audit-logs` | Admin-only, workspace-scoped audit history |

Login is at `POST /auth/login`; `POST /auth/logout` revokes the current session, and `GET /auth/me` returns the authenticated user. All other API requests require the HttpOnly session cookie. Mutating create/upload/job requests require an `Idempotency-Key`. Projects and assets are scoped to the authenticated user's workspace. Local files are stored outside the static web root under `PRIVATE_STORAGE_DIR`, with opaque filenames; original names and storage keys are not returned as public paths.

Finding JSON and CSV exports are authenticated and scoped to the current workspace; inaccessible job IDs return 404. CSV cells beginning with `=`, `+`, `-`, or `@` are prefixed with an apostrophe to prevent spreadsheet formula execution. Reviewers and admins may mark a finding as an AI-generated shot and optionally save a regeneration prompt; the report displays and exports it only for marked findings. Include the generation model when known, reference asset names, and constraints. The prompt is optional guidance and does not imply that an editor must regenerate the shot. The PDF report is generated from the currently loaded report data in the browser; demo-mode PDF and finding exports use sample fixtures only.

## Architecture and integration status

- `app/api/routes`: versioned project, asset, job, finding, approval and version endpoints.
- `app/core`: environment configuration, cookie-session authentication, and role dependencies.
- `app/schemas`: strict Pydantic contracts and validated finding/evidence structures.
- `app/db`: SQLAlchemy models and sessions for projects, assets/versions, references, rubrics, jobs, findings/evidence, decisions, approvals, consent and outcomes.
- `app/services/media`: ffprobe validation, FFmpeg keyframe/audio extraction, PySceneDetect scene sampling, local Faster Whisper transcription, local PaddleOCR text/position extraction, and timestamped visual-review frame extraction.
- `app/services/media/checks.py`: ffprobe metadata and FFmpeg blackdetect, freezedetect, silencedetect and ebur128 checks. Findings are measurement-backed with timestamped evidence.
- `app/services/media/checks_config.py`: all profile thresholds and severities, explicitly marked as pilot values. Brand-film black/frozen-frame findings cannot be `must_fix`.
- `app/services/ai`: provider protocol, configurable Gemini REST and Files API adapter, bounded reference/script loading and extraction, seven focused visual-review checks, four shared-upload full-video checks, and frame/reference/timestamp evidence validation. Gemini receives structured JSON constraints, labelled reference files, extracted script text, sampled frames, or the complete video with audio; timeout, rate limit, HTTP, schema, missing-context, and unverifiable-evidence outcomes are explicit per-check statuses.
- `app/services/jobs`: Celery/Redis enqueue, status persistence, cancellation and retry contracts.

The API and Next.js client are connected through a same-origin server-side proxy, which forwards the session cookie without exposing it to browser JavaScript. CORS and unsafe request origins are restricted to configured origins. The dashboard's "Ready for review" count requires complete technical, visual (including local scene/OCR), creative-effectiveness, territory, order-of-events, speech/lip-sync, local speech-transcription, and attention-risk checks, with no blocking must-fix or stop/hold findings and a complete rights checklist. It means ready for human review, not approved.

## Integration status and limitations

- The Gemini adapter is connected to the Celery review worker and covered by mocked provider/worker tests. It has **not** been tested against a real Gemini account/API key; configure a key and run a real review before treating provider connectivity or model output quality as verified.
- Gemini visual checks review selected still frames and supplied references only. They do not evaluate motion, audio, full-video continuity, factual truth, rights, rubric scores, or approval readiness. Local OCR is limited to scene-selected frames; local transcription analyzes extracted audio, but neither proves factual accuracy or intended wording. The separate Gemini order-of-events and speech/lip-sync checks use the complete video with audio. Rubric criteria that cannot be assessed from still frames are explicitly excluded from visual findings.
- Redis/Celery has not been tested against a live broker. Configure Redis to run jobs asynchronously.
- FFmpeg/ffprobe must be available on `PATH`. Tests generate black-section, silent-audio and clean videos with FFmpeg and run the real checks against them.
- Technical-check thresholds are pilot values and require product/platform review before production use. They do not determine creative quality or approve a video.
- Faster Whisper and PaddleOCR inference run locally on CPU. Their timestamped transcript and position-bearing OCR results are persisted with review checks; scripted comparisons and safe-zone overlaps should be confirmed by a human reviewer.
- Local filesystem storage is the default; an optional S3-compatible adapter is available. Production TLS, provider-side encryption, object-store policy and retention, malware-scanner availability, and key rotation remain deployment-specific and unverified.
- Session authentication is implemented for individual users, but federated identity/OIDC and production deployment hardening remain future work.
- Per-job model usage is metered from provider token-usage responses and capped; input/output prices and estimate assumptions must be kept current with the provider's published rates.

## Environment variables

See [.env.example](./.env.example). Important values:

- `DATABASE_URL`: SQLite local default or a PostgreSQL `postgresql+psycopg://...` URL.
- `ENVIRONMENT`: set to `production` to enable Secure session cookies; production must use HTTPS.
- `ALLOWED_ORIGINS`: exact trusted origins allowed to make unsafe API requests.
- `ARTICOG_SAFE_ZONE_CONFIG_JSON`: optional override for Reels, Stories and Feed essential-text safe-zone margins, in percent.
- `ASSET_SIGNING_SECRET`: HMAC secret for 5-minute asset download URLs.
- `PRIVATE_STORAGE_DIR`: private local upload directory.
- `MALWARE_SCAN_ENABLED`, `MALWARE_SCANNER`, `CLAMAV_HOST`, `CLAMAV_PORT`, `CLAMAV_TIMEOUT_SECONDS`: configure upload scanning. Enable it for deployments accepting real uploads; a configured scanner failure blocks the upload.
- `DATABASE_URL`: account and session storage is in the configured application database.
- `REDIS_URL`: optional Redis broker URL for Celery.
- `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_TIMEOUT_SECONDS`: server-only provider configuration.
- `AI_PROVIDER`: `gemini` (default) or `local`; local requires `LOCAL_AI_BASE_URL` and `LOCAL_AI_MODEL`.
- `GEMINI_MODEL_PRICES_JSON`, `GEMINI_JOB_COST_LIMIT_USD`: configured model token prices and per-job spending cap.
- `REVIEW_ESTIMATE_FIXED_SECONDS`, `REVIEW_ESTIMATE_SECONDS_PER_VIDEO_MINUTE`: estimate display assumptions.
- `MAX_VISUAL_REFERENCE_FILE_BYTES`, `MAX_VISUAL_REFERENCE_TOTAL_BYTES`, `MAX_APPROVED_SCRIPT_BYTES`: limits for files included in Gemini requests and script extraction.
- `FFMPEG_BIN`, `FFPROBE_BIN`, `MEDIA_TIMEOUT_SECONDS`: media tool configuration.
