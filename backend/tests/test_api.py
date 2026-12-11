import os
from pathlib import Path
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit
from types import SimpleNamespace
from unittest.mock import patch

test_root = tempfile.TemporaryDirectory(prefix="articog-api-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(test_root.name) / 'test.db').as_posix()}"
os.environ["PRIVATE_STORAGE_DIR"] = str(Path(test_root.name) / "private")
os.environ["REDIS_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["ASSET_SIGNING_SECRET"] = "test-only-signing-secret-that-is-long-enough"
os.environ["ARTICOG_API_TOKENS_JSON"] = '{"test-token-a":"workspace-a","test-token-b":"workspace-b"}'

from fastapi.testclient import TestClient
import httpx

from app.db.base import Base
from app.db import models  # noqa: F401
from app.db.models import Asset, EvidenceRecord, Finding, ReviewJob
from app.db.session import SessionLocal, engine
from app.main import app
from app.services.ai.providers import (
    AIProviderError,
    AIProviderRateLimited,
    AIProviderTimeout,
    AIProviderUnavailable,
    FindingBatch,
)
from app.services.ai.gemini import GeminiProvider


class ReviewApiTests(unittest.TestCase):
    def setUp(self) -> None:
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        self.assertIn(models.Project.__tablename__, Base.metadata.tables)
        self.client = TestClient(app)
        self.auth = {"Authorization": "Bearer test-token-a"}

    def tearDown(self) -> None:
        self.client.close()

    @classmethod
    def tearDownClass(cls) -> None:
        engine.dispose()
        test_root.cleanup()

    def create_project(self, idempotency_key: str = "project-key-00000001") -> dict:
        response = self.client.post(
            "/api/v1/projects",
            headers={**self.auth, "Idempotency-Key": idempotency_key},
            json={
                "name": "Test review",
                "video_type": "meta_ad",
                "objective": "Lead generation",
                "audience": "New customers",
                "platform_placement": "Instagram Reels",
                "territory": "India",
                "language": "English",
                "production_stage": "rough_cut",
            },
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_health_is_public_and_authenticated_routes_are_not(self) -> None:
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        response = self.client.get("/api/v1/projects/00000000-0000-0000-0000-000000000001")
        self.assertEqual(response.status_code, 401)

    def test_project_creation_is_idempotent_and_workspace_scoped(self) -> None:
        project = self.create_project()
        repeated = self.client.post(
            "/api/v1/projects",
            headers={**self.auth, "Idempotency-Key": "project-key-00000001"},
            json={
                "name": "Test review",
                "video_type": "meta_ad",
                "objective": "Lead generation",
                "audience": "New customers",
                "platform_placement": "Instagram Reels",
                "territory": "India",
                "language": "English",
                "production_stage": "rough_cut",
            },
        )
        self.assertEqual(repeated.status_code, 200)
        self.assertEqual(repeated.json()["id"], project["id"])
        project_list = self.client.get("/api/v1/projects", headers=self.auth)
        self.assertEqual(project_list.status_code, 200)
        self.assertEqual(project_list.json()[0]["reference_count"], 0)
        other_workspace_list = self.client.get(
            "/api/v1/projects",
            headers={"Authorization": "Bearer test-token-b"},
        )
        self.assertEqual(other_workspace_list.json(), [])
        conflict = self.client.post(
            "/api/v1/projects",
            headers={**self.auth, "Idempotency-Key": "project-key-00000001"},
            json={
                "name": "Different data",
                "video_type": "meta_ad",
                "objective": "Lead generation",
                "audience": "New customers",
                "platform_placement": "Instagram Reels",
                "territory": "India",
                "language": "English",
                "production_stage": "rough_cut",
            },
        )
        self.assertEqual(conflict.status_code, 409)
        other_workspace = self.client.get(
            f"/api/v1/projects/{project['id']}",
            headers={"Authorization": "Bearer test-token-b"},
        )
        self.assertEqual(other_workspace.status_code, 404)

    def test_project_list_and_job_read_support_workspace_scoped_review_details(self) -> None:
        project = self.create_project()
        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="details-asset-key-0001",
                category="main_video",
                original_filename="details.mp4",
                storage_key=str(Path(test_root.name) / "details.mp4"),
                media_type="video/mp4",
                size_bytes=1,
                version=1,
                validated=True,
            )
            session.add(asset)
            session.flush()
            job = ReviewJob(
                workspace_id="workspace-a",
                project_id=project["id"],
                main_asset_id=asset.id,
                idempotency_key="details-job-key-000001",
                status="completed",
                stage="completed",
                progress=100,
            )
            session.add(job)
            session.commit()
            asset_id = asset.id
            job_id = job.id

        project_summary = self.client.get("/api/v1/projects", headers=self.auth).json()[0]
        self.assertEqual(project_summary["latest_job_id"], str(job_id))
        job_response = self.client.get(f"/api/v1/jobs/{job_id}", headers=self.auth)
        self.assertEqual(job_response.status_code, 200, job_response.text)
        self.assertEqual(job_response.json()["main_asset_id"], str(asset_id))
        hidden_job = self.client.get(
            f"/api/v1/jobs/{job_id}",
            headers={"Authorization": "Bearer test-token-b"},
        )
        self.assertEqual(hidden_job.status_code, 404)

    def test_upload_validation_signed_access_and_deletion(self) -> None:
        project = self.create_project()
        invalid = self.client.post(
            f"/api/v1/projects/{project['id']}/assets",
            headers={**self.auth, "Idempotency-Key": "invalid-file-key-0001"},
            data={"category": "main_video"},
            files={"upload": ("not-video.mp4", b"not an mp4", "video/mp4")},
        )
        self.assertEqual(invalid.status_code, 415)

        payload = b"\x00\x00\x00\x18ftypisom0000"
        uploaded = self.client.post(
            f"/api/v1/projects/{project['id']}/assets",
            headers={**self.auth, "Idempotency-Key": "main-video-key-00001"},
            data={"category": "main_video"},
            files={"upload": ("ad.mp4", payload, "video/mp4")},
        )
        self.assertEqual(uploaded.status_code, 201, uploaded.text)
        asset = uploaded.json()
        self.assertNotIn("storage_key", asset)

        signed = self.client.get(f"/api/v1/assets/{asset['id']}/signed-url", headers=self.auth)
        self.assertEqual(signed.status_code, 200, signed.text)
        signed_path = urlsplit(signed.json()["url"])
        private_file = self.client.get(signed_path.path + "?" + signed_path.query)
        self.assertEqual(private_file.status_code, 200)
        self.assertEqual(private_file.content, payload)
        ranged_file = self.client.get(
            signed_path.path + "?" + signed_path.query,
            headers={"Range": "bytes=0-4"},
        )
        self.assertEqual(ranged_file.status_code, 206)
        self.assertEqual(ranged_file.headers["content-range"], f"bytes 0-4/{len(payload)}")
        self.assertEqual(ranged_file.headers["accept-ranges"], "bytes")
        self.assertEqual(ranged_file.headers["content-length"], "5")
        self.assertEqual(ranged_file.content, payload[:5])

        reference = self.client.post(
            f"/api/v1/projects/{project['id']}/assets",
            headers={**self.auth, "Idempotency-Key": "script-asset-key-00001"},
            data={"category": "approved_script"},
            files={"upload": ("approved.txt", b"Approved script", "text/plain")},
        )
        self.assertEqual(reference.status_code, 201, reference.text)
        reference_delete = self.client.delete(
            f"/api/v1/assets/{reference.json()['id']}",
            headers=self.auth,
        )
        self.assertEqual(reference_delete.status_code, 204)
        missing_reference = self.client.get(
            f"/api/v1/assets/{reference.json()['id']}/download",
            headers=self.auth,
        )
        self.assertEqual(missing_reference.status_code, 404)

        query = parse_qs(signed_path.query)
        query["signature"] = ["0" * 64]
        forged_query = "&".join(f"{key}={values[0]}" for key, values in query.items())
        forged = self.client.get(f"{signed_path.path}?{forged_query}")
        self.assertEqual(forged.status_code, 403)

        with patch(
            "app.api.routes.assets.probe_video",
            return_value={
                "duration_seconds": 10.0,
                "width": 1080,
                "height": 1920,
                "aspect_ratio": 9 / 16,
                "frame_rate": 30.0,
                "video_codec": "h264",
                "audio_codec": "aac",
                "has_audio": True,
            },
        ):
            validation = self.client.post(f"/api/v1/assets/{asset['id']}/validate-video", headers=self.auth)
        self.assertEqual(validation.status_code, 200)
        self.assertTrue(validation.json()["valid"])

        job_response = self.client.post(
            f"/api/v1/projects/{project['id']}/jobs",
            headers={**self.auth, "Idempotency-Key": "review-job-key-00001"},
            json={"main_asset_id": asset["id"]},
        )
        self.assertEqual(job_response.status_code, 503)
        self.assertEqual(job_response.json()["detail"]["code"], "QUEUE_NOT_CONFIGURED")
        with SessionLocal() as session:
            job = session.query(ReviewJob).one()
            self.assertEqual(job.status, "failed")
            self.assertEqual(job.error_code, "QUEUE_NOT_CONFIGURED")

        retained = self.client.delete(f"/api/v1/assets/{asset['id']}", headers=self.auth)
        self.assertEqual(retained.status_code, 409)

    def test_request_validation_does_not_echo_submitted_values(self) -> None:
        response = self.client.post(
            "/api/v1/projects",
            headers={**self.auth, "Idempotency-Key": "invalid-schema-key-0001"},
            json={"name": "sensitive title"},
        )
        self.assertEqual(response.status_code, 422)
        self.assertNotIn("sensitive title", response.text)
        self.assertEqual(response.json()["detail"]["code"], "VALIDATION_ERROR")

    def test_findings_schema_and_unconfigured_provider_never_create_results(self) -> None:
        batch = FindingBatch.model_validate({"findings": []})
        self.assertEqual(batch.findings, [])
        with self.assertRaises(AIProviderUnavailable):
            import asyncio

            asyncio.run(GeminiProvider().generate_findings("not sent"))

    def test_findings_endpoint_returns_measured_technical_contract(self) -> None:
        project = self.create_project()
        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="finding-asset-key-0001",
                category="main_video",
                original_filename="measured.mp4",
                storage_key=str(Path(test_root.name) / "measured.mp4"),
                media_type="video/mp4",
                size_bytes=1,
                version=1,
                validated=True,
            )
            session.add(asset)
            session.flush()
            job = ReviewJob(
                workspace_id="workspace-a",
                project_id=project["id"],
                main_asset_id=asset.id,
                idempotency_key="finding-job-key-00001",
                status="completed",
                stage="completed",
                progress=100,
            )
            session.add(job)
            session.flush()
            finding = Finding(
                workspace_id="workspace-a",
                job_id=job.id,
                dedupe_key="measured-check-key-00000000000000000000000000000000",
                code="AUDIO_SILENCE_INTERVAL",
                category="technical",
                severity="must_fix",
                title="Sustained silence detected",
                description="FFmpeg measured a silent interval.",
                suggested_fix="Review the interval.",
                confidence=1.0,
            )
            session.add(finding)
            session.flush()
            session.add(
                EvidenceRecord(
                    workspace_id="workspace-a",
                    finding_id=finding.id,
                    asset_id=asset.id,
                    start_seconds=1.25,
                    end_seconds=2.5,
                    evidence_type="ffmpeg_silencedetect",
                    evidence_class="A",
                    quote_or_observation="Measured silence interval: 1.250s from 1.250s to 2.500s.",
                )
            )
            job_id = job.id
            session.commit()

        response = self.client.get(f"/api/v1/jobs/{job_id}/findings", headers=self.auth)
        self.assertEqual(response.status_code, 200, response.text)
        finding_read = response.json()["findings"][0]
        self.assertEqual(finding_read["severity"], "must_fix")
        self.assertEqual(finding_read["category"], "technical")
        self.assertEqual(finding_read["suggested_fix"], "Review the interval.")
        evidence = finding_read["evidence"][0]
        self.assertEqual(evidence["evidence_class"], "A")
        self.assertEqual(evidence["start_seconds"], 1.25)
        self.assertEqual(evidence["end_seconds"], 2.5)
        self.assertIn("Measured silence interval", evidence["quote_or_observation"])
        project_summary = self.client.get("/api/v1/projects", headers=self.auth).json()[0]
        self.assertEqual(project_summary["latest_job_id"], str(job_id))
        self.assertTrue(project_summary["latest_job_has_must_fix"])

    def test_retry_resets_incomplete_results_and_preserves_workspace_scope(self) -> None:
        project = self.create_project()
        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="retry-asset-key-00001",
                category="main_video",
                original_filename="retry.mp4",
                storage_key=str(Path(test_root.name) / "retry.mp4"),
                media_type="video/mp4",
                size_bytes=1,
                version=1,
                validated=True,
            )
            session.add(asset)
            session.flush()
            job = ReviewJob(
                workspace_id="workspace-a",
                project_id=project["id"],
                main_asset_id=asset.id,
                idempotency_key="retry-job-key-000001",
                status="failed",
                stage="failed",
                progress=20,
                error_code="MEDIA_CHECK_TIMEOUT",
                check_results_json=[
                    {
                        "check_id": "metadata",
                        "status": "incomplete",
                        "message": "Probe timed out.",
                        "measured_values": {},
                        "error_code": "MEDIA_CHECK_TIMEOUT",
                    }
                ],
            )
            session.add(job)
            session.commit()
            job_id = job.id

        with patch("app.api.routes.jobs.enqueue_review", return_value="queued-test-task"):
            response = self.client.post(f"/api/v1/jobs/{job_id}/retry", headers=self.auth)
        self.assertEqual(response.status_code, 202, response.text)
        self.assertEqual(response.json()["status"], "queued")
        self.assertEqual(response.json()["retry_count"], 1)
        self.assertEqual(response.json()["check_results_json"], [])
        hidden = self.client.post(
            f"/api/v1/jobs/{job_id}/retry",
            headers={"Authorization": "Bearer test-token-b"},
        )
        self.assertEqual(hidden.status_code, 404)


class GeminiAdapterTests(unittest.IsolatedAsyncioTestCase):
    class Response:
        def __init__(self, status_code: int, body: dict | None = None, headers: dict | None = None) -> None:
            self.status_code = status_code
            self._body = body or {}
            self.headers = headers or {}
            self.is_error = status_code >= 400

        def json(self) -> dict:
            return self._body

    class Client:
        def __init__(self, response: object | Exception) -> None:
            self.response = response

        async def __aenter__(self) -> "GeminiAdapterTests.Client":
            return self

        async def __aexit__(self, exception_type, exception, traceback) -> None:
            del exception_type, exception, traceback
            return None

        async def post(self, *args, **kwargs):
            del args, kwargs
            if isinstance(self.response, Exception):
                raise self.response
            return self.response

    def settings(self) -> SimpleNamespace:
        return SimpleNamespace(
            gemini_api_key="test-key-never-sent",
            gemini_model="gemini-test",
            gemini_timeout_seconds=0.1,
        )

    @patch("app.services.ai.gemini.get_settings")
    @patch("app.services.ai.gemini.httpx.AsyncClient")
    async def test_rate_limit_and_timeout_are_typed(self, client_factory, settings_factory) -> None:
        settings_factory.return_value = self.settings()
        client_factory.return_value = self.Client(self.Response(429, headers={"Retry-After": "7"}))
        with self.assertRaises(AIProviderRateLimited) as rate_error:
            await GeminiProvider().generate_findings("test prompt")
        self.assertEqual(rate_error.exception.retry_after, "7")

        client_factory.return_value = self.Client(httpx.ReadTimeout("timeout"))
        with self.assertRaises(AIProviderTimeout):
            await GeminiProvider().generate_findings("test prompt")

    @patch("app.services.ai.gemini.get_settings")
    @patch("app.services.ai.gemini.httpx.AsyncClient")
    async def test_malformed_provider_content_is_rejected(self, client_factory, settings_factory) -> None:
        settings_factory.return_value = self.settings()
        client_factory.return_value = self.Client(
            self.Response(
                200,
                {"candidates": [{"content": {"parts": [{"text": '{"findings":[{"made_up":true}]}'}]}}]},
            )
        )
        with self.assertRaises(AIProviderError):
            await GeminiProvider().generate_findings("test prompt")


if __name__ == "__main__":
    unittest.main()
