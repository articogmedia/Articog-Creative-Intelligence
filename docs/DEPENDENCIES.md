# Backend runtime dependencies

## Direct application dependency register

The Python entries list the version constraints declared in
[`backend/requirements.txt`](../backend/requirements.txt), not a single
reproducible lock resolution. The frontend entries use the versions resolved
in `package-lock.json`. A licence is marked **Unverified** unless this project
has checked the corresponding package's licence record; a package name or
manifest alone is not evidence of licence terms.

| Ecosystem | Dependency | Declared/resolved version | License | Use |
|---|---|---:|---|---|
| Python | FastAPI | `>=0.115,<1` | Unverified | HTTP API framework and routing. |
| Python | Uvicorn `[standard]` | `>=0.30,<1` | Unverified | ASGI application server. |
| Python | Pydantic | `>=2.8,<3` | Unverified | Request, response and settings validation. |
| Python | pydantic-settings | `>=2.5,<3` | Unverified | Environment-backed application configuration. |
| Python | SQLAlchemy | `>=2,<3` | Unverified | ORM and database access. |
| Python | Alembic | `1.14.1` | MIT | Versioned database migrations; licence is recorded below. |
| Python | boto3 | `1.35.99` | Apache-2.0 | Optional S3-compatible storage adapter; licence is recorded below. |
| Python | psycopg `[binary]` | `>=3.2,<4` | Unverified | PostgreSQL driver. |
| Python | python-multipart | `>=0.0.12,<1` | Unverified | Multipart upload parsing. |
| Python | httpx | `>=0.27,<1` | Unverified | Outbound HTTP requests to configured AI providers. |
| Python | Celery `[redis]` | `>=5.4,<6` | Unverified | Asynchronous job queue and Redis transport. |
| Python | pypdf | `>=5,<7` | Unverified | Reading uploaded PDF scripts and documents. |
| Python | PySceneDetect (`scenedetect`) | `0.7.4` | BSD-3-Clause | Local shot-boundary detection; licence is recorded below. |
| Python | Faster Whisper (`faster-whisper`) | `1.2.1` | MIT | Local timestamped speech transcription; licence is recorded below. |
| Python | PaddleOCR (`paddleocr`) | `3.8.0` | Apache-2.0 | Local image text detection/recognition; licence is recorded below. |
| Python | PaddlePaddle CPU (`paddlepaddle`) | `3.3.1` | Apache-2.0 | Runtime for local PaddleOCR inference; licence is recorded below. |
| Python | opencv-python | `>=4.9,<6` | Unverified | Video frame decoding and picture-signal measurements. |
| Python | NumPy | `>=1.26,<3` | Unverified | Array operations for local media analysis. |
| npm | jspdf | `4.2.1` | MIT | Browser-side PDF report export. |
| npm | lucide-react | `0.468.0` | ISC | Frontend interface icons. |
| npm | next | `15.5.31` | MIT | Next.js application framework. |
| npm | react | `19.3.1` | MIT | Frontend component runtime. |
| npm | react-dom | `19.3.1` | MIT | Browser DOM renderer. |
| npm dev | @tailwindcss/postcss | `4.3.5` | MIT | Tailwind CSS build integration. |
| npm dev | @types/node | `22.20.8` | MIT | Node.js TypeScript declarations. |
| npm dev | @types/react | `19.3.3` | MIT | React TypeScript declarations. |
| npm dev | @types/react-dom | `19.3.0` | MIT | React DOM TypeScript declarations. |
| npm dev | eslint | `9.39.5` | MIT | JavaScript/TypeScript linting. |
| npm dev | eslint-config-next | `15.5.31` | MIT | Next.js lint rules. |
| npm dev | tailwindcss | `4.3.5` | MIT | Utility CSS framework and build-time processing. |
| npm dev | TypeScript | `5.9.3` | Apache-2.0 | Type checking and JavaScript compilation. |
| npm override | postcss | `8.5.35` | Unverified | Pinned transitive CSS processor version. |

Frontend package versions and licences above were read from the checked-in
lockfile metadata. The Python licence entries marked unverified need
verification against the installed/resolved package versions before production
approval. This table records direct dependencies, not every transitive
dependency; see `package-lock.json` and the Python environment lock/export
when one is created.

## Database migrations

| Library | Version | License | Purpose | Source |
|---|---:|---|---|---|
| Alembic (`alembic`) | 1.14.1 | MIT | The single versioned schema migration path for SQLite and PostgreSQL. | [PyPI metadata](https://pypi.org/project/alembic/1.14.1/), [license](https://github.com/sqlalchemy/alembic/blob/rel_1_14_1/LICENSE) |

## Optional Compose PostgreSQL service

| Component | Version | License | Purpose | Source |
|---|---:|---|---|---|
| Official PostgreSQL container (`postgres`) | `17.5-alpine3.21` | PostgreSQL License; Alpine base packages retain their respective licenses. | Optional local/test database service under the `postgres` Compose profile. No password is included in tracked files and no host port is published. | [Official image tags](https://hub.docker.com/_/postgres), [PostgreSQL license](https://www.postgresql.org/about/licence/) |

The default Compose profile continues to use SQLite. The optional PostgreSQL container is not configured for TLS and is not a production deployment template. Production deployments must configure PostgreSQL TLS with certificate verification and manage credentials outside the repository.

## Storage adapter boundary

The `StorageBackend` protocol in `backend/app/services/storage.py` is the adapter interface for private storage. Local disk remains the default. The optional S3-compatible adapter requires environment-only credentials, stages each upload locally, requires a successful malware scan before writing the object, uses short-lived presigned downloads, and removes derivative objects during retention deletion. Provider-side encryption is requested with SSE-S3 by default or SSE-KMS when configured; provider enforcement and key policy must be verified by each operator.

| Library | Version | License | Purpose | Source |
|---|---:|---|---|---|
| boto3 | 1.35.99 | Apache-2.0 | Optional S3-compatible object storage client; lazily imported only when `STORAGE_BACKEND=s3`. | [PyPI metadata](https://pypi.org/project/boto3/1.35.99/), [license](https://github.com/boto/boto3/blob/1.35.99/LICENSE) |

| Optional local test service | Version | License | Purpose | Source |
|---|---:|---|---|---|
| MinIO (`minio/minio`) | `RELEASE.2025-02-07T23-21-09Z` | AGPL-3.0 | Optional S3-compatible test service under the `minio` Compose profile; not enabled by default. | [Image tag](https://hub.docker.com/r/minio/minio/tags?name=RELEASE.2025-02-07T23-21-09Z), [license](https://github.com/minio/minio/blob/RELEASE.2025-02-07T23-21-09Z/LICENSE) |

MinIO requires operator-supplied root credentials. S3-mode uploads fail closed unless a malware scanner is enabled and reachable; MinIO availability, object encryption, IAM policy, retention lifecycle, and signed URL access have not been verified against a live service.

## Optional VMAF runtime

VMAF is invoked through the configured FFmpeg binary and is attempted only when a Delivery QC job includes a reference master. It is not a Python package dependency. The score is informational unless a buyer's current sheet supplies an acceptance rule; this spec supplies none.

| Component | Build inspected | License | Purpose | Source |
|---|---|---|---|---|
| libvmaf through FFmpeg's `libvmaf` filter | Windows host build `ffmpeg version 9.0.1-full_build-www.gyan.dev`, `libavfilter 12.1.101`, configured with `--enable-libvmaf` (inspected 2026-12-16). The binary does not report the linked libvmaf release/commit, so that component revision is unverified. | BSD-2-Clause-Patent | Optional local comparison of an uploaded master to a supplied reference master. If the deployed FFmpeg lacks the filter, the check is incomplete. | [Netflix VMAF license](https://github.com/Netflix/vmaf/blob/master/LICENSE), [FFmpeg libvmaf filter documentation](https://ffmpeg.org/ffmpeg-filters.html#libvmaf) |

This records the FFmpeg/libvmaf-enabled build inspected in the development environment; it does not assert that every deployment binary uses the same build. Verify the configured FFmpeg build and applicable distribution licenses in each deployment. The VMAF comparison does not certify buyer compliance or approve a video.

## Optional local vision model endpoint

The `AI_PROVIDER=local` adapter sends bounded image/text requests to the OpenAI-compatible endpoint configured by `LOCAL_AI_BASE_URL` and `LOCAL_AI_MODEL`. The app does not download, install, or bundle a model, and reports local inference cost as zero. Operators must verify the exact model and endpoint software version, model licence, commercial-use rights, acceptable-use terms, and data handling before use. Qwen-VL and any other model name are configuration examples only; no model licence has been verified or approved by this project.

The adapter uses the existing `httpx` dependency and standard-library frame/data handling; it adds no Python package dependency. Pilot comparison can invoke both Gemini and local inference, so it requires current Gemini prices and may make paid Gemini calls.

## Local media and OCR dependencies

License and compatibility checks recorded on 2026-12-14, before installation. These components run inference in the local worker; they do not call a paid inference API. First use downloads public model files into the local model cache; keep that cache on private storage and pre-download the files during deployment if workers have no outbound network access.

## Runtime libraries

| Library | Version | License | Purpose | Source |
|---|---:|---|---|---|
| PySceneDetect (`scenedetect`) | 0.7.4 | BSD-3-Clause | Detect shot boundaries locally and select timestamped review frames. No model weights. | [PyPI metadata](https://pypi.org/project/scenedetect/0.7.4/), [license](https://github.com/Breakthrough/PySceneDetect/blob/main/LICENSE) |
| Faster Whisper (`faster-whisper`) | 1.2.1 | MIT | Run timestamped, multilingual speech transcription locally via CTranslate2. | [PyPI metadata](https://pypi.org/project/faster-whisper/1.2.1/), [license](https://github.com/SYSTRAN/faster-whisper/blob/master/LICENSE) |
| PaddleOCR (`paddleocr`) | 3.8.0 | Apache-2.0 | Detect and recognize text locally, returning text polygons for placement checks. | [PyPI metadata](https://pypi.org/project/paddleocr/3.8.0/), [license](https://github.com/PaddlePaddle/PaddleOCR/blob/main/LICENSE) |
| PaddlePaddle (`paddlepaddle`, CPU) | 3.3.1 | Apache-2.0 | Local inference runtime required by PaddleOCR. PyPI publishes a Windows CPython 3.13 wheel. | [PyPI metadata and wheels](https://pypi.org/project/paddlepaddle/3.3.1/), [license](https://github.com/PaddlePaddle/Paddle/blob/develop/LICENSE) |

## Model files

Model repositories and immutable revisions inspected during the pre-install license audit. The license listed is the model repository's declared license, not a separate legal opinion.

| Model | Revision/version | License | Purpose | Source |
|---|---|---|---|---|
| `Systran/faster-whisper-small` | `536b0662742c02347bc0e980a01041f333bce120` | MIT | Multilingual speech transcription, including Hindi (`hi`) and Telugu (`te`); use the `small` model with CPU int8 inference. | [Model card and license](https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120) |
| `PaddlePaddle/PP-OCRv5_mobile_det` | `0d63e78e2b680928f6b1747d76a08db6e645efb7` | Apache-2.0 | Locate text polygons in sampled frames. | [Model card and license](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det/tree/0d63e78e2b680928f6b1747d76a08db6e645efb7) |
| `PaddlePaddle/PP-OCRv5_mobile_rec` | `682f20538d8c086cb2128e5cfac775e6c4904e85` | Apache-2.0 | Recognize the default English/Chinese/Japanese text path. | [Model card and license](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_rec/tree/682f20538d8c086cb2128e5cfac775e6c4904e85) |
| `PaddlePaddle/devanagari_PP-OCRv5_mobile_rec` | `99dcce6d196bd4aaf268c7a5c72c3cc9f3ea4932` | Apache-2.0 | Recognize Devanagari text for Hindi-language projects. | [Model card and license](https://huggingface.co/PaddlePaddle/devanagari_PP-OCRv5_mobile_rec/tree/99dcce6d196bd4aaf268c7a5c72c3cc9f3ea4932) |
| `PaddlePaddle/te_PP-OCRv5_mobile_rec` | `151ab3b1c2f2a058f07a944416b92e9eaec6bf36` | Apache-2.0 | Recognize Telugu text for Telugu-language projects. | [Model card and license](https://huggingface.co/PaddlePaddle/te_PP-OCRv5_mobile_rec/tree/151ab3b1c2f2a058f07a944416b92e9eaec6bf36) |

Runtime selections: Faster Whisper loads the `small` multilingual model; PaddleOCR selects the `PP-OCRv5_mobile_det` detector and English/default, Devanagari, or Telugu recognizer aliases according to the project language. These aliases download into their package-managed local caches on first use. The immutable Hugging Face revisions above document the models reviewed for licensing; package-managed aliases are not currently constrained to those exact revisions. Pre-warm/cache the models before deploying an offline worker, and re-check the upstream model card/license before changing the model family, alias, or package version.

PaddleOCR model-family and language references: [PP-OCRv5 multilingual models](https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/algorithm/PP-OCRv5/PP-OCRv5_multi_languages.en.md). Local model inference failures are recorded as incomplete checks; they are never converted into successful empty results.

## Video Ad Scorer evaluation

Evaluation date: 2026-12-15. This checklist was completed before any
`video-ad-scorer` code was copied or adapted.

| Check | Result |
|---|---|
| Repository | [`admin-selka/video-ad-scorer`](https://github.com/admin-selka/video-ad-scorer) |
| Exact commit | [`0e05dc257d768f3c689e44e0c745d43ac223fa11`](https://github.com/admin-selka/video-ad-scorer/commit/0e05dc257d768f3c689e44e0c745d43ac223fa11) (`Initial public release`) |
| Maintenance status | **Stale / not actively maintained.** The repository has only this initial public commit, last pushed on 2026-11-01; it is not archived and has no open issues, but there has been no subsequent maintenance activity. |
| Licence | MIT License. GitHub reports `MIT`; the exact commit contains a root `LICENSE` with the same SPDX licence. |
| Required notices | Preserve the copyright line and the full permission notice in copies or substantial portions. The exact commit's notice is: `Copyright (c) 2026 Alex Vence` followed by the MIT permission notice below. |
| Cloud/API dependency | The source's Gemini audit requires `GOOGLE_API_KEY`, uploads the video with `google.generativeai`'s Files API, and calls Gemini 2.5 Flash. We will reuse the existing app's Gemini provider instead of importing the source's `google-generativeai` dependency. |
| Go/no-go | **GO, with the exact commit pinned.** The licence is clear and compatible. Reuse only the source's deterministic motion/cut-rhythm measures and Meta policy-risk flag design; do not reuse its Whisper transcription, audio extraction, score formulas, cloud audit implementation, or practitioner rule-file claims as authoritative Meta policy. |

### MIT notice from the exact commit

Copyright (c) 2026 Alex Vence

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## ABCD Detector evaluation

Evaluation date: 2026-12-15. This checklist was completed before any
ABCD Detector code was copied or adapted.

| Check | Result |
|---|---|
| Repository | [`google-marketing-solutions/abcds-detector`](https://github.com/google-marketing-solutions/abcds-detector) |
| Exact commit | [`bb995ae7e2dc7bf358231d10c214bac5a5ed0d53`](https://github.com/google-marketing-solutions/abcds-detector/commit/bb995ae7e2dc7bf358231d10c214bac5a5ed0d53) (`Merge pull request #64 from google-marketing-solutions/add-creator-features`) |
| Maintenance status | **Active.** The exact commit was authored 2026-12-02 and the repository was pushed 2026-12-07. The repository is not archived. |
| Licence | Apache License 2.0. GitHub reports `Apache-2.0`; the exact commit contains a root `LICENSE` with the Apache 2.0 terms. |
| Required notices | Preserve the root `LICENSE`, `Copyright 2024 Google LLC`, and the README's statement that `ABCDs Detector is NOT an official Google product`. No separate root `NOTICE` file exists at the exact commit. |
| Model and cloud dependencies | Uses the Google `google-genai` SDK and Gemini models. The README defaults to `gemini-3.8-flash`, and the exact commit pins `google-genai==2.28.0`. GCS and optional BigQuery/YouTube integrations use `google-cloud-storage`, `google-cloud-bigquery`, and `google-api-python-client`. |
| API cost | **Paid cloud service.** The README requires a Gemini API key or Vertex AI credentials, Google Cloud billing, and enabled Google Cloud APIs. Gemini and Google Cloud usage is billed according to the selected model/API and usage volume; the repository does not provide a fixed per-review cost. |
| Go/no-go | **NO-GO.** The repository is actively maintained and Apache-2.0 licensed, but its primary evaluation path requires paid Gemini/GCP services and usage-variable API cost. It is not suitable for this local-first, virality-safe integration. No ABCD Detector code was copied or adapted. |

## ContinuityGuard evaluation

Evaluation date: 2026-12-15. This checklist was completed before any
ContinuityGuard code was copied or adapted.

| Check | Result |
|---|---|
| Repository | [`RudrenduPaul/ContinuityGuard`](https://github.com/RudrenduPaul/ContinuityGuard) |
| Exact commit | [`a433f9fa766d319e4d3ad144801d05d52ad51e79`](https://github.com/RudrenduPaul/ContinuityGuard/commit/a433f9fa766d319e4d3ad144801d05d52ad51e79) (`Publish to npm via Trusted Publishing and bump to 0.1.6`) |
| Maintenance status | **Low activity / stale.** The exact commit is the latest commit and is dated 2026-09-25. It is not archived, but no later maintenance activity is visible as of 2026-12-15. |
| Licence | Apache License 2.0. GitHub reports `Apache-2.0`; the exact commit contains a root `LICENSE` with the Apache 2.0 terms. |
| Required notices | Preserve the root `LICENSE` and Apache 2.0 attribution/notice requirements. For the bundled model, preserve `src/score/models/NOTICE.md`, which documents the 14 MB `mobilenetv2-7.onnx` model as MobileNetV2-1.0 from ONNX Model Zoo, trained on ImageNet, with Apache-2.0 licensing. |
| Model and cloud dependencies | The source's character-consistency path uses a bundled, local MobileNetV2-7 ONNX model through `onnxruntime-node`. The source states that it makes no network calls and requires no API key. The physics-plausibility heuristic is deterministic and local. |
| API cost | **No paid cloud API.** The repository is designed as a free, local-only CLI and states that no account, API key, upload step, or paid tier is required. Local CPU/runtime cost only. |
| Go/no-go | **GO, pinned to the exact commit.** The source license and bundled model notice are clear, the implementation is local/offline, and no paid cloud service is required. Use only the deterministic motion-discontinuity heuristic that we lack; do not reuse the bundled model or any unlicensed code. The stale maintenance status is accepted with exact-commit pinning. |
