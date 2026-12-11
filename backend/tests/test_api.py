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
from sqlalchemy import select

from app.db.base import Base
from app.db import models  # noqa: F401
from app.db.models import Asset, ConsentRecord, EvidenceRecord, Finding, ReviewerDecision, ReviewJob
from app.db.session import SessionLocal, engine
from app.main import app
from app.services.ai.providers import (
    AIProviderInvalidResponse,
    AIProviderRateLimited,
    AIProviderTimeout,
    AIProviderUnavailable,
    FindingBatch,
    ProviderImage,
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

    def create_project(
        self,
        idempotency_key: str = "project-key-00000001",
        auth: dict[str, str] | None = None,
    ) -> dict:
        response = self.client.post(
            "/api/v1/projects",
            headers={**(auth or self.auth), "Idempotency-Key": idempotency_key},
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

    def test_project_summary_and_must_fix_counts_are_workspace_scoped(self) -> None:
        completed_project = self.create_project("summary-project-completed-0001")
        queued_project = self.create_project("summary-project-queued-00001")
        failed_project = self.create_project("summary-project-failed-00001")
        no_job_project = self.create_project("summary-project-no-job-0001")
        ready_project = self.create_project("summary-project-ready-000001")
        incomplete_project = self.create_project("summary-project-incomplete-01")
        other_workspace_project = self.create_project(
            "summary-project-other-workspace",
            auth={"Authorization": "Bearer test-token-b"},
        )

        with SessionLocal() as session:
            for index, (project, status_value, finding_count) in enumerate(
                [
                    (completed_project, "completed", 2),
                    (queued_project, "queued", 0),
                    (failed_project, "failed", 0),
                ]
            ):
                asset = Asset(
                    workspace_id="workspace-a",
                    project_id=project["id"],
                    idempotency_key=f"summary-asset-key-{index:04}",
                    category="main_video",
                    original_filename="summary.mp4",
                    storage_key=str(Path(test_root.name) / f"summary-{index}.mp4"),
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
                    idempotency_key=f"summary-job-key-{index:04}",
                    status=status_value,
                    stage=status_value,
                    progress=100 if status_value == "completed" else 0,
                )
                session.add(job)
                session.flush()
                for finding_index in range(finding_count):
                    session.add(
                        Finding(
                            workspace_id="workspace-a",
                            job_id=job.id,
                            dedupe_key=f"summary-finding-{finding_index:04}",
                            code=f"SUMMARY_CHECK_{finding_index}",
                            category="technical",
                            severity="must_fix",
                            title="Measured technical issue",
                            description="A measured technical issue was found.",
                            suggested_fix="Review the measured interval.",
                            confidence=1.0,
                        )
                    )
            for index, (project, check_status) in enumerate(
                [
                    (ready_project, "complete"),
                    (incomplete_project, "incomplete"),
                ],
                start=3,
            ):
                asset = Asset(
                    workspace_id="workspace-a",
                    project_id=project["id"],
                    idempotency_key=f"summary-asset-key-{index:04}",
                    category="main_video",
                    original_filename="summary.mp4",
                    storage_key=str(Path(test_root.name) / f"summary-{index}.mp4"),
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
                    idempotency_key=f"summary-job-key-{index:04}",
                    status="completed",
                    stage="completed",
                    progress=100,
                    check_results_json=[
                        {
                            "check_id": check_id,
                            "status": check_status if check_id == "loudness" else "complete",
                            "message": "Test check result.",
                            "measured_values": {},
                            "error_code": None,
                        }
                        for check_id in (
                            "metadata",
                            "black_frames",
                            "frozen_frames",
                            "silence",
                            "loudness",
                        )
                    ],
                )
                session.add(job)
            session.commit()

        summary_response = self.client.get("/api/v1/projects/summary", headers=self.auth)
        self.assertEqual(summary_response.status_code, 200, summary_response.text)
        self.assertEqual(
            summary_response.json(),
            {
                "total_reviews": 6,
                "fix_first": 1,
                "in_progress": 1,
                "failed": 1,
                "ready_for_review": 1,
                "must_fix_findings": 2,
            },
        )
        other_summary = self.client.get(
            "/api/v1/projects/summary",
            headers={"Authorization": "Bearer test-token-b"},
        )
        self.assertEqual(other_summary.status_code, 200, other_summary.text)
        self.assertEqual(
            other_summary.json(),
            {
                "total_reviews": 1,
                "fix_first": 0,
                "in_progress": 0,
                "failed": 0,
                "ready_for_review": 0,
                "must_fix_findings": 0,
            },
        )

        project_rows = {
            row["id"]: row
            for row in self.client.get("/api/v1/projects", headers=self.auth).json()
        }
        self.assertEqual(project_rows[completed_project["id"]]["latest_job_must_fix_count"], 2)
        self.assertTrue(project_rows[completed_project["id"]]["latest_job_has_must_fix"])
        self.assertEqual(project_rows[queued_project["id"]]["latest_job_must_fix_count"], 0)
        self.assertIsNone(project_rows[no_job_project["id"]]["latest_job_must_fix_count"])
        self.assertTrue(project_rows[ready_project["id"]]["latest_job_ready_for_review"])
        self.assertFalse(project_rows[incomplete_project["id"]]["latest_job_ready_for_review"])
        self.assertNotIn(other_workspace_project["id"], project_rows)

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
            visual_finding = Finding(
                workspace_id="workspace-a",
                job_id=job.id,
                dedupe_key="visual-frame-key-000000000000000000000000000000",
                code="VISUAL_PRODUCT_OBSCURED",
                category="visual",
                severity="should_fix",
                title="Product is obscured",
                description="The product is partly hidden in the supplied frame.",
                suggested_fix="Reframe the shot so the product is visible.",
                confidence=0.75,
            )
            session.add(visual_finding)
            session.flush()
            session.add(
                EvidenceRecord(
                    workspace_id="workspace-a",
                    finding_id=visual_finding.id,
                    asset_id=asset.id,
                    start_seconds=2.5,
                    end_seconds=2.5,
                    evidence_type="gemini_frame_observation",
                    evidence_class="B",
                    quote_or_observation="The product is partly behind a foreground object.",
                )
            )
            job_id = job.id
            session.commit()

        response = self.client.get(f"/api/v1/jobs/{job_id}/findings", headers=self.auth)
        self.assertEqual(response.status_code, 200, response.text)
        finding_read = next(
            item for item in response.json()["findings"] if item["code"] == "AUDIO_SILENCE_INTERVAL"
        )
        visual_read = next(
            item for item in response.json()["findings"] if item["code"] == "VISUAL_PRODUCT_OBSCURED"
        )
        self.assertEqual(finding_read["severity"], "must_fix")
        self.assertEqual(finding_read["review_status"], "open")
        self.assertEqual(
            finding_read["comparison_key"],
            "measured-check-key-00000000000000000000000000000000",
        )
        self.assertEqual(finding_read["category"], "technical")
        self.assertEqual(finding_read["suggested_fix"], "Review the interval.")
        evidence = finding_read["evidence"][0]
        self.assertEqual(evidence["evidence_class"], "A")
        self.assertEqual(evidence["start_seconds"], 1.25)
        self.assertEqual(evidence["end_seconds"], 2.5)
        self.assertIn("Measured silence interval", evidence["quote_or_observation"])
        self.assertEqual(visual_read["category"], "visual")
        self.assertEqual(visual_read["evidence"][0]["evidence_class"], "B")
        self.assertEqual(visual_read["evidence"][0]["start_seconds"], 2.5)
        project_summary = self.client.get("/api/v1/projects", headers=self.auth).json()[0]
        self.assertEqual(project_summary["latest_job_id"], str(job_id))
        self.assertTrue(project_summary["latest_job_has_must_fix"])

        for decision in ("accepted", "rejected", "intentional", "open"):
            update = self.client.patch(
                f"/api/v1/findings/{finding_read['id']}/decision",
                headers=self.auth,
                json={"decision": decision},
            )
            self.assertEqual(update.status_code, 200, update.text)
            current = self.client.get(
                f"/api/v1/jobs/{job_id}/findings",
                headers=self.auth,
            ).json()["findings"][0]
            self.assertEqual(current["review_status"], decision)

    def test_label_rights_checklist_is_saved_and_workspace_scoped(self) -> None:
        project = self.create_project("rights-checklist-project-0001")
        default = self.client.get(
            f"/api/v1/projects/{project['id']}/label-rights-checklist",
            headers=self.auth,
        )
        self.assertEqual(default.status_code, 200, default.text)
        self.assertFalse(default.json()["complete"])
        self.assertEqual(default.json()["checklist"]["ai_generated_content"], "not_checked")
        self.assertEqual(default.json()["checklist"]["india_asci_label"], "not_checked")

        check_fields = (
            "india_asci_label",
            "india_it_rules_declaration",
            "new_york_ai_people_disclosure",
            "california_ai_performer_disclosure",
            "us_ftc_ai_testimonial",
            "music_license",
            "footage_license",
            "trademark_permission",
            "voice_consent",
            "likeness_consent",
            "stock_license",
            "model_generated_asset_rights",
            "approved_claim_evidence",
            "platform_territory_limits",
            "client_sign_off",
        )
        checklist = {
            "ai_generated_content": "present",
            "ai_generated_components": ["person", "voice"],
            **{field: "confirmed" for field in check_fields},
        }
        saved = self.client.patch(
            f"/api/v1/projects/{project['id']}/label-rights-checklist",
            headers=self.auth,
            json=checklist,
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertTrue(saved.json()["complete"])
        self.assertEqual(saved.json()["checklist"]["ai_generated_components"], ["person", "voice"])

        with SessionLocal() as session:
            record = session.scalar(
                select(ConsentRecord).where(
                    ConsentRecord.workspace_id == "workspace-a",
                    ConsentRecord.project_id == project["id"],
                    ConsentRecord.consent_type == "label_rights_checklist",
                )
            )
            self.assertIsNotNone(record)
            self.assertTrue(record.granted)
            self.assertEqual(record.details_json["client_sign_off"], "confirmed")

        hidden = self.client.get(
            f"/api/v1/projects/{project['id']}/label-rights-checklist",
            headers={"Authorization": "Bearer test-token-b"},
        )
        self.assertEqual(hidden.status_code, 404)
        invalid = self.client.patch(
            f"/api/v1/projects/{project['id']}/label-rights-checklist",
            headers=self.auth,
            json={"ai_generated_content": "present"},
        )
        self.assertEqual(invalid.status_code, 422)

    def test_version_history_returns_scoped_versions_and_stable_finding_keys(self) -> None:
        project = self.create_project("version-history-project-0001")
        persistent_key = "a" * 64
        fixed_key = "b" * 64
        new_key = "c" * 64

        with SessionLocal() as session:
            for version, findings in (
                (1, ((persistent_key, "AUDIO_SILENCE_INTERVAL"), (fixed_key, "VIDEO_BLACK_INTERVAL"))),
                (2, ((persistent_key, "AUDIO_SILENCE_INTERVAL"), (new_key, "VIDEO_FROZEN_INTERVAL"))),
            ):
                asset = Asset(
                    workspace_id="workspace-a",
                    project_id=project["id"],
                    idempotency_key=f"version-history-asset-{version:04}",
                    category="main_video",
                    original_filename=f"version-{version}.mp4",
                    storage_key=str(Path(test_root.name) / f"version-{version}.mp4"),
                    media_type="video/mp4",
                    size_bytes=1,
                    version=version,
                    validated=True,
                )
                session.add(asset)
                session.flush()
                job = ReviewJob(
                    workspace_id="workspace-a",
                    project_id=project["id"],
                    main_asset_id=asset.id,
                    idempotency_key=f"version-history-job-{version:04}",
                    status="completed",
                    stage="completed",
                    progress=100,
                )
                session.add(job)
                session.flush()
                for finding_index, (comparison_key, code) in enumerate(findings):
                    finding = Finding(
                        workspace_id="workspace-a",
                        job_id=job.id,
                        dedupe_key=comparison_key,
                        code=code,
                        category="technical",
                        severity="should_fix",
                        title=f"Measured issue {finding_index}",
                        description="A measured technical issue.",
                        suggested_fix="Review the measured interval.",
                        confidence=1.0,
                    )
                    session.add(finding)
                    session.flush()
                    session.add(
                        EvidenceRecord(
                            workspace_id="workspace-a",
                            finding_id=finding.id,
                            asset_id=asset.id,
                            start_seconds=1.0,
                            end_seconds=2.0,
                            evidence_type="ffmpeg_silencedetect",
                            evidence_class="A",
                            quote_or_observation="Measured interval from 1.0 to 2.0 seconds.",
                        )
                    )
                    if version == 2 and comparison_key == persistent_key:
                        session.add(
                            ReviewerDecision(
                                workspace_id="workspace-a",
                                finding_id=finding.id,
                                reviewer_id="reviewer-a",
                                decision="intentional",
                            )
                        )
            session.commit()

        response = self.client.get(
            f"/api/v1/projects/{project['id']}/versions",
            headers=self.auth,
        )
        self.assertEqual(response.status_code, 200, response.text)
        versions = response.json()["versions"]
        self.assertEqual([version["asset"]["version"] for version in versions], [1, 2])
        first_keys = {finding["comparison_key"] for finding in versions[0]["findings"]}
        second_findings = {
            finding["comparison_key"]: finding
            for finding in versions[1]["findings"]
        }
        self.assertEqual(first_keys, {persistent_key, fixed_key})
        self.assertEqual(set(second_findings), {persistent_key, new_key})
        self.assertEqual(second_findings[persistent_key]["review_status"], "intentional")

        hidden = self.client.get(
            f"/api/v1/projects/{project['id']}/versions",
            headers={"Authorization": "Bearer test-token-b"},
        )
        self.assertEqual(hidden.status_code, 404)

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
            self.calls = []

        async def __aenter__(self) -> "GeminiAdapterTests.Client":
            return self

        async def __aexit__(self, exception_type, exception, traceback) -> None:
            del exception_type, exception, traceback
            return None

        async def post(self, *args, **kwargs):
            self.calls.append((args, kwargs))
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
        with self.assertRaises(AIProviderInvalidResponse):
            await GeminiProvider().generate_findings("test prompt")

    @patch("app.services.ai.gemini.get_settings")
    @patch("app.services.ai.gemini.httpx.AsyncClient")
    async def test_frame_images_and_findings_schema_are_sent(self, client_factory, settings_factory) -> None:
        settings_factory.return_value = self.settings()
        client = self.Client(
            self.Response(
                200,
                {
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": (
                                            '{"findings":[{"code":"VISUAL_TEXT_CROPPED",'
                                            '"severity":"should_fix","title":"Text is cropped",'
                                            '"description":"The title is clipped at the right edge.",'
                                            '"suggested_fix":"Reposition the title within the safe area.",'
                                            '"confidence":0.8,"evidence":[{"start_seconds":2.5,'
                                            '"end_seconds":2.5,"evidence_type":"gemini_frame_observation",'
                                            '"evidence_class":"B","quote_or_observation":"The final letter '
                                            'touches the right edge at 2.5 seconds."}]}]}'
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        )
        client_factory.return_value = client
        image = ProviderImage(2.5, "image/jpeg", b"frame-bytes")
        batch = await GeminiProvider().generate_findings("visual review prompt", [image])
        request = client.calls[0][1]["json"]
        parts = request["contents"][0]["parts"]
        self.assertEqual(len(batch.findings), 1)
        self.assertEqual(parts[0]["text"], "visual review prompt")
        self.assertEqual(parts[2]["inline_data"]["mime_type"], "image/jpeg")
        self.assertEqual(parts[2]["inline_data"]["data"], "ZnJhbWUtYnl0ZXM=")
        self.assertEqual(request["generationConfig"]["responseMimeType"], "application/json")
        self.assertIn("evidence", request["generationConfig"]["responseSchema"]["properties"]["findings"]["items"]["properties"])


if __name__ == "__main__":
    unittest.main()
