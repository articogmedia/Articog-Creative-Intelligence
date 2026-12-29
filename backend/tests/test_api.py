import csv
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib.parse import parse_qs, urlsplit
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

test_root = tempfile.TemporaryDirectory(prefix="articog-api-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{(Path(test_root.name) / 'test.db').as_posix()}"
os.environ["PRIVATE_STORAGE_DIR"] = str(Path(test_root.name) / "private")
os.environ["REDIS_URL"] = ""
os.environ["GEMINI_API_KEY"] = ""
os.environ["GEMINI_MODEL"] = "gemini-3.8-flash"
os.environ["GEMINI_DETAILED_MODEL"] = ""
os.environ["GEMINI_MODEL_PRICES_JSON"] = (
    '{"gemini-3.8-flash":{"input_usd_per_million_tokens":0.1,'
    '"output_usd_per_million_tokens":0.4}}'
)
os.environ["GEMINI_JOB_COST_LIMIT_USD"] = "2.00"
os.environ["GEMINI_FILM_COST_LIMIT_USD"] = "0.50"
os.environ["ASSET_SIGNING_SECRET"] = "test-only-signing-secret-that-is-long-enough"

from app.core.config import Settings, get_settings

get_settings.cache_clear()

from fastapi.testclient import TestClient
import httpx
from sqlalchemy import select

from app.db.base import Base
from app.db import models  # noqa: F401
from app.db.models import (
    Asset,
    ConsentRecord,
    EvidenceRecord,
    FilmScene,
    Finding,
    OutcomeRecord,
    ReviewerDecision,
    ReviewJob,
    User,
)
from app.db.session import SessionLocal, engine
from app.api.routes.findings import _safe_csv_cell
from app.main import _safe_log_path, app
from app.schemas.reviews import ClientReportEvidence, Evidence, EvidenceClass, VideoType
from app.services.ai.providers import (
    AIProviderInvalidResponse,
    AIProviderRateLimited,
    AIProviderTimeout,
    AIProviderUnavailable,
    CreativeAssessmentBatch,
    FindingBatch,
    ProviderImage,
    ProviderReference,
)
from app.services.ai.costs import reset_current_model, set_current_model
from app.services.ai.gemini import GeminiProvider
from app.services.auth import hash_password
from app.services.rubrics import get_rubric_profile
import app.services.rubrics as rubric_service
from app.services.outcomes import creative_version_hash

TEST_PASSWORD = "Correct-Horse-Battery"
TEST_PASSWORD_HASH = hash_password(TEST_PASSWORD)


class ReviewApiTests(unittest.TestCase):
    def test_evidence_schema_accepts_all_specification_classes(self) -> None:
        for evidence_class in EvidenceClass:
            with self.subTest(evidence_class=evidence_class.value):
                evidence = Evidence(
                    start_seconds=1,
                    end_seconds=2,
                    evidence_type="test",
                    evidence_class=evidence_class,
                    quote_or_observation="Evidence text",
                )
                public_evidence = ClientReportEvidence(
                    start_seconds=1,
                    end_seconds=2,
                    evidence_class=evidence_class,
                    quote_or_observation="Evidence text",
                )
                self.assertEqual(evidence.evidence_class, evidence_class)
                self.assertEqual(public_evidence.evidence_class, evidence_class)

    def setUp(self) -> None:
        Base.metadata.drop_all(bind=engine)
        Base.metadata.create_all(bind=engine)
        self.assertIn(models.Project.__tablename__, Base.metadata.tables)
        with SessionLocal() as session:
            users = [
                User(
                    workspace_id="workspace-a",
                    email="admin@example.test",
                    display_name="Workspace Admin",
                    password_hash=TEST_PASSWORD_HASH,
                    role="admin",
                ),
                User(
                    workspace_id="workspace-a",
                    email="reviewer@example.test",
                    display_name="Workspace Reviewer",
                    password_hash=TEST_PASSWORD_HASH,
                    role="reviewer",
                ),
                User(
                    workspace_id="workspace-a",
                    email="editor@example.test",
                    display_name="Workspace Editor",
                    password_hash=TEST_PASSWORD_HASH,
                    role="editor",
                ),
                User(
                    workspace_id="workspace-b",
                    email="other-admin@example.test",
                    display_name="Other Workspace Admin",
                    password_hash=TEST_PASSWORD_HASH,
                    role="admin",
                ),
            ]
            session.add_all(users)
            session.flush()
            self.admin_user_id = users[0].id
            self.reviewer_user_id = users[1].id
            self.editor_user_id = users[2].id
            session.commit()
        self.client = TestClient(app)
        self.other_client = TestClient(app)
        self.reviewer_client = TestClient(app)
        self.editor_client = TestClient(app)
        login_response = self.client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.test", "password": TEST_PASSWORD},
        )
        self.assertEqual(login_response.status_code, 200, login_response.text)
        self.assertEqual(
            self.other_client.post(
                "/api/v1/auth/login",
                json={"email": "other-admin@example.test", "password": TEST_PASSWORD},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.reviewer_client.post(
                "/api/v1/auth/login",
                json={"email": "reviewer@example.test", "password": TEST_PASSWORD},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.editor_client.post(
                "/api/v1/auth/login",
                json={"email": "editor@example.test", "password": TEST_PASSWORD},
            ).status_code,
            200,
        )
        self.auth: dict[str, str] = {}

    def tearDown(self) -> None:
        self.client.close()
        self.other_client.close()
        self.reviewer_client.close()
        self.editor_client.close()

    @classmethod
    def tearDownClass(cls) -> None:
        engine.dispose()
        test_root.cleanup()

    def create_project(
        self,
        idempotency_key: str = "project-key-00000001",
        client: TestClient | None = None,
    ) -> dict:
        response = (client or self.client).post(
            "/api/v1/projects",
            headers={"Idempotency-Key": idempotency_key},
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

    def create_client_report_job(self, suffix: str, description: str) -> tuple[str, str]:
        project = self.create_project(f"client-report-project-{suffix}")
        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key=f"client-report-asset-{suffix}",
                category="main_video",
                original_filename="review.mp4",
                storage_key=str(Path(test_root.name) / f"client-report-{suffix}.mp4"),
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
                idempotency_key=f"client-report-job-{suffix}",
                status="completed",
            )
            session.add(job)
            session.flush()
            finding = Finding(
                workspace_id="workspace-a",
                job_id=job.id,
                dedupe_key=f"client-report-dedupe-{suffix}",
                code="CLIENT_REPORT_TEST",
                category="visual",
                severity="must_fix",
                title="Client report fixture",
                description=description,
                suggested_fix="Review the timestamped evidence.",
                confidence=0.9,
                ai_generated_shot=True,
                regeneration_prompt="Optional regeneration guidance.",
            )
            session.add(finding)
            session.flush()
            session.add(
                EvidenceRecord(
                    workspace_id="workspace-a",
                    finding_id=finding.id,
                    start_seconds=1.5,
                    end_seconds=2.5,
                    evidence_type="model_observation",
                    evidence_class="B",
                    quote_or_observation="The product is obscured.",
                )
            )
            session.add(
                ReviewerDecision(
                    workspace_id="workspace-a",
                    finding_id=finding.id,
                    reviewer_id=self.reviewer_user_id,
                    reviewer_user_id=self.reviewer_user_id,
                    decision="rejected",
                    comment="Private internal decision note.",
                )
            )
            session.commit()
            return job.id, finding.id

    def test_api_health_and_docs_require_a_user_session(self) -> None:
        unauthenticated = TestClient(app)
        try:
            self.assertEqual(
                unauthenticated.get("/health/live").json(),
                {"status": "ok"},
            )
            self.assertEqual(
                unauthenticated.get("/api/v1/film-review-guidance").status_code,
                401,
            )
            self.assertEqual(unauthenticated.get("/health").status_code, 401)
            self.assertEqual(unauthenticated.get("/api/v1/projects").status_code, 401)
            self.assertEqual(
                unauthenticated.get(
                    "/api/v1/projects",
                    headers={"Authorization": "Bearer test-token-a"},
                ).status_code,
                401,
            )
            self.assertEqual(unauthenticated.get("/openapi.json").status_code, 404)
        finally:
            unauthenticated.close()
        self.assertEqual(self.client.get("/health").json()["status"], "ok")
        guidance = self.client.get("/api/v1/film-review-guidance")
        self.assertEqual(guidance.status_code, 200, guidance.text)
        self.assertIn("fantasy_sci_fi", guidance.json()["genres"])
        performance = next(
            item
            for item in guidance.json()["rough_cut_areas"]
            if item["area"] == "performance"
        )
        self.assertEqual(performance["who_decides"], "director only")

    def test_film_consent_scenes_and_story_ordered_continuity_are_scoped_and_audited(self) -> None:
        project_response = self.client.post(
            "/api/v1/projects",
            headers={"Idempotency-Key": "film-project-key-0001"},
            json={
                "name": "Feature film fixture",
                "video_type": "feature_film",
                "objective": "Scene continuity review",
                "audience": "Internal review team",
                "platform_placement": "Internal",
                "territory": "Global",
                "language": "English",
                "production_stage": "rough_cut",
            },
        )
        self.assertEqual(project_response.status_code, 201, project_response.text)
        project_id = project_response.json()["id"]
        anonymous = TestClient(app)
        try:
            self.assertEqual(
                anonymous.get(f"/api/v1/projects/{project_id}/film-scenes").status_code,
                401,
            )
        finally:
            anonymous.close()
        self.assertEqual(
            self.other_client.get(f"/api/v1/projects/{project_id}/film-scenes").status_code,
            404,
        )

        consent = {
            "footage_destination": "Project storage",
            "retention_period": "30 days",
            "authorized_viewers": ["producer", "director"],
            "written_consent": "The project team consents to this processing.",
        }
        self.assertEqual(
            self.editor_client.put(
                f"/api/v1/projects/{project_id}/film-consent",
                json=consent,
            ).status_code,
            403,
        )
        consent_response = self.client.put(
            f"/api/v1/projects/{project_id}/film-consent",
            json=consent,
        )
        self.assertEqual(consent_response.status_code, 200, consent_response.text)
        self.assertEqual(consent_response.json()["approved_by"], "Workspace Admin")

        scenes = (
            (
                "scene-later",
                {
                    "story_order": 2,
                    "summary": "The character returns to the room.",
                    "continuity_start": {"coat": "wet"},
                    "continuity_end": {"coat": "wet"},
                },
            ),
            (
                "scene-earlier",
                {
                    "story_order": 1,
                    "summary": "The character enters the room.",
                    "continuity_start": {"coat": "dry"},
                    "continuity_end": {"coat": "dry"},
                },
            ),
        )
        for scene_id, payload in scenes:
            response = self.client.put(
                f"/api/v1/projects/{project_id}/film-scenes/{scene_id}",
                json=payload,
            )
            self.assertEqual(response.status_code, 200, response.text)

        ledger = self.client.get(f"/api/v1/projects/{project_id}/film-ledger")
        self.assertEqual(ledger.status_code, 200, ledger.text)
        self.assertEqual(ledger.json()[0]["previous_scene_id"], "scene-earlier")
        self.assertEqual(ledger.json()[0]["current_scene_id"], "scene-later")
        self.assertEqual(ledger.json()[0]["status"], "needs_discussion")
        marked_fix = self.client.patch(
            f"/api/v1/projects/{project_id}/film-scenes/scene-later/decision",
            json={"decision": "fix"},
        )
        self.assertEqual(marked_fix.status_code, 200, marked_fix.text)
        self.assertEqual(marked_fix.json()["decision"], "fix")
        marked_discuss = self.client.patch(
            f"/api/v1/projects/{project_id}/film-scenes/scene-later/decision",
            json={"decision": "discuss"},
        )
        self.assertEqual(marked_discuss.status_code, 200, marked_discuss.text)
        self.assertEqual(marked_discuss.json()["decision"], "discuss")
        invalid_keep = self.client.patch(
            f"/api/v1/projects/{project_id}/film-scenes/scene-later/decision",
            json={"decision": "keep"},
        )
        self.assertEqual(invalid_keep.status_code, 422)
        kept = self.client.patch(
            f"/api/v1/projects/{project_id}/film-scenes/scene-later/decision",
            json={"decision": "keep", "reason": "The wet coat is intentional."},
        )
        self.assertEqual(kept.status_code, 200, kept.text)
        self.assertEqual(kept.json()["intentional_reason"], "The wet coat is intentional.")
        audit = self.client.get("/api/v1/audit-logs")
        self.assertIn("film.consent.recorded", {event["action"] for event in audit.json()["events"]})

    def test_film_screenplay_parse_is_consent_gated_scoped_and_audited(self) -> None:
        project = self.client.post(
            "/api/v1/projects",
            headers={"Idempotency-Key": "film-screenplay-project-0001"},
            json={
                "name": "Screenplay parse fixture",
                "video_type": "feature_film",
                "objective": "Scene extraction",
                "audience": "Internal",
                "platform_placement": "Internal",
                "territory": "Global",
                "language": "English",
                "production_stage": "rough_cut",
            },
        )
        self.assertEqual(project.status_code, 201, project.text)
        project_id = project.json()["id"]
        endpoint = f"/api/v1/projects/{project_id}/film-screenplay/parse"
        script = (
            "INT. APARTMENT - KITCHEN - NIGHT\n"
            "MAYA wears a jacket and picks up the phone and keys.\n"
            "EXT. CITY STREET - DAY\n"
            "Maya exits.\n"
        ).encode()
        upload = {"screenplay": ("fixture.txt", script, "text/plain")}
        with TestClient(app) as anonymous:
            self.assertEqual(anonymous.post(endpoint, files=upload).status_code, 401)
        self.assertEqual(
            self.other_client.post(endpoint, files=upload).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(endpoint, files=upload).status_code,
            409,
        )
        consent = self.client.put(
            f"/api/v1/projects/{project_id}/film-consent",
            json={
                "footage_destination": "Project storage",
                "retention_period": "30 days",
                "authorized_viewers": ["producer", "director"],
                "written_consent": "The project team consents to this processing.",
            },
        )
        self.assertEqual(consent.status_code, 200, consent.text)

        response = self.client.post(endpoint, files=upload)

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["extraction_method"], "deterministic_text_mentions")
        self.assertEqual(len(body["scenes"]), 2)
        self.assertEqual(body["scenes"][0]["location"], "APARTMENT - KITCHEN")
        self.assertEqual(body["scenes"][0]["props"], ["keys", "phone"])
        self.assertEqual(body["scenes"][0]["costume"], ["jacket"])
        audit = self.client.get("/api/v1/audit-logs")
        self.assertIn(
            "film.screenplay.parsed",
            {event["action"] for event in audit.json()["events"]},
        )

    def test_daily_footage_visual_review_requires_authorized_human_adjudication(self) -> None:
        project = self.client.post(
            "/api/v1/projects",
            headers={"Idempotency-Key": "film-takes-project-key-0001"},
            json={
                "name": "Daily footage fixture",
                "video_type": "feature_film",
                "objective": "Take comparison",
                "audience": "Internal",
                "platform_placement": "Internal",
                "territory": "Global",
                "language": "English",
                "production_stage": "rough_cut",
            },
        )
        self.assertEqual(project.status_code, 201, project.text)
        project_id = project.json()["id"]
        endpoint = f"/api/v1/projects/{project_id}/film-takes"
        take_bytes = b"\x00\x00\x00\x18ftypisom-fixture"
        form = {
            "scene_id": "scene-01",
            "take_number": "1",
            "observations_json": json.dumps(
                {
                    "props": ["phone"],
                    "hair": "long",
                    "costume": ["jacket"],
                    "eye_line": "center",
                    "screen_direction": "left",
                    "dialogue": "Hello there.",
                }
            ),
        }
        video = ("take-1.mp4", take_bytes, "video/mp4")
        with TestClient(app) as anonymous:
            self.assertEqual(
                anonymous.post(
                    endpoint,
                    headers={"Idempotency-Key": "film-take-anonymous-key-001"},
                    data=form,
                    files={"upload": video},
                ).status_code,
                401,
            )
        self.assertEqual(
            self.other_client.post(
                endpoint,
                headers={"Idempotency-Key": "film-take-other-ws-key-001"},
                data=form,
                files={"upload": video},
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.post(
                endpoint,
                headers={"Idempotency-Key": "film-take-no-consent-0001"},
                data=form,
                files={"upload": video},
            ).status_code,
            409,
        )
        consent = self.client.put(
            f"/api/v1/projects/{project_id}/film-consent",
            json={
                "footage_destination": "Project storage",
                "retention_period": "30 days",
                "authorized_viewers": ["producer", "director"],
                "written_consent": "The project team consents to this processing.",
            },
        )
        self.assertEqual(consent.status_code, 200, consent.text)
        scene = self.client.put(
            f"/api/v1/projects/{project_id}/film-scenes/scene-01",
            json={
                "story_order": 0,
                "props": ["phone"],
                "costume": ["jacket"],
                "screen_direction": "left",
                "action_state": {
                    "hair": "long",
                    "eye_line": "center",
                    "dialogue": "Hello there.",
                },
            },
        )
        self.assertEqual(scene.status_code, 200, scene.text)
        first = self.client.post(
            endpoint,
            headers={"Idempotency-Key": "film-take-upload-key-0001"},
            data=form,
            files={"upload": video},
        )
        self.assertEqual(first.status_code, 201, first.text)
        second_form = {
            **form,
            "take_number": "2",
            "observations_json": json.dumps(
                {
                    "props": ["phone"],
                    "hair": "short",
                    "costume": ["jacket"],
                    "eye_line": "center",
                    "screen_direction": "left",
                    "dialogue": "Hello, there.",
                }
            ),
        }
        second = self.client.post(
            endpoint,
            headers={"Idempotency-Key": "film-take-upload-key-0002"},
            data=second_form,
            files={"upload": ("take-2.mp4", take_bytes, "video/mp4")},
        )
        self.assertEqual(second.status_code, 201, second.text)
        response = self.client.get(
            f"/api/v1/projects/{project_id}/film-scenes/scene-01/takes"
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual([take["take_number"] for take in body["takes"]], [1, 2])
        differences = [
            item
            for item in body["differences"]
            if item["previous_take_number"] == 1
        ]
        self.assertEqual({item["field"] for item in differences}, {"hair", "dialogue"})
        hair_difference = next(item for item in differences if item["field"] == "hair")
        dialogue_difference = next(item for item in differences if item["field"] == "dialogue")
        self.assertEqual(hair_difference["status"], "incomplete")
        self.assertTrue(hair_difference["needs_visual_review"])
        self.assertEqual(dialogue_difference["status"], "complete")
        review_endpoint = (
            f"/api/v1/projects/{project_id}/film-scenes/scene-01/"
            "takes/1/visual-review"
        )
        review_payload = {
            "previous_take_number": None,
            "assessments": [
                {"field": "props", "decision": "consistent"},
                {"field": "hair", "decision": "difference", "note": "Hair is shorter."},
                {"field": "costume", "decision": "consistent"},
                {"field": "eye_line", "decision": "consistent"},
                {"field": "screen_direction", "decision": "consistent"},
            ],
        }
        self.assertEqual(
            self.editor_client.post(review_endpoint, json=review_payload).status_code,
            403,
        )
        invalid_review = self.client.post(
            review_endpoint,
            json={
                **review_payload,
                "assessments": review_payload["assessments"][:-1],
            },
        )
        self.assertEqual(invalid_review.status_code, 422)
        reviewed = self.client.post(review_endpoint, json=review_payload)
        self.assertEqual(reviewed.status_code, 200, reviewed.text)
        reviewed_body = reviewed.json()
        self.assertEqual(len(reviewed_body["visual_reviews"]), 1)
        self.assertEqual(
            reviewed_body["visual_reviews"][0]["assessments"][1]["note"],
            "Hair is shorter.",
        )
        self.assertTrue(
            any(
                check["field"] == "hair"
                and check["status"] == "complete"
                and "Human visual review recorded as difference" in check["message"]
                for check in reviewed_body["checks"]
            )
        )
        stale = self.client.post(
            review_endpoint,
            json={**review_payload, "previous_take_number": 2},
        )
        self.assertEqual(stale.status_code, 409)
        audit = self.client.get("/api/v1/audit-logs")
        actions = {event["action"] for event in audit.json()["events"]}
        self.assertIn("film.take.uploaded", actions)
        self.assertIn("film.takes.read", actions)
        self.assertIn("film.take.visual_reviewed", actions)

    def test_film_sync_verification_requires_a_reviewer_note_and_can_be_revoked(self) -> None:
        project_response = self.client.post(
            "/api/v1/projects",
            headers={"Idempotency-Key": "film-sync-project-key-0001"},
            json={
                "name": "Film sync fixture",
                "video_type": "feature_film",
                "objective": "Verify final-master synchronization",
                "audience": "Internal",
                "platform_placement": "Internal",
                "territory": "Global",
                "language": "English",
                "production_stage": "final_master",
            },
        )
        self.assertEqual(project_response.status_code, 201, project_response.text)
        project = project_response.json()
        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="film-sync-asset-key-0001",
                category="main_video",
                original_filename="master.mp4",
                storage_key="film-sync-master.mp4",
                media_type="video/mp4",
                size_bytes=64,
            )
            session.add(asset)
            session.flush()
            job = ReviewJob(
                workspace_id="workspace-a",
                project_id=project["id"],
                main_asset_id=asset.id,
                idempotency_key="film-sync-job-key-0001",
                status="completed",
                review_mode="film",
                check_results_json=[
                    {
                        "check_id": "film_subtitle_audio_sync",
                        "status": "incomplete",
                        "message": "Transcript comparison needs a human review.",
                        "measured_values": {"alignment_verified": False},
                        "error_code": "SUBTITLE_SYNC_REQUIRES_HUMAN_REVIEW",
                    },
                    {
                        "check_id": "film_caption_audio_sync",
                        "status": "incomplete",
                        "message": "Caption synchronization is not verified.",
                        "measured_values": {"alignment_verified": False},
                        "error_code": "CAPTION_CONTENT_SYNC_REQUIRES_REVIEW",
                    },
                    {
                        "check_id": "film_credits_presence",
                        "status": "incomplete",
                        "message": "OCR screening needs human confirmation.",
                        "measured_values": {
                            "text_detected_frame_count": 1,
                            "presence_verified": False,
                        },
                        "error_code": "CREDITS_REVIEW_REQUIRED",
                    },
                    {
                        "check_id": "film_cut_continuity",
                        "status": "incomplete",
                        "message": "Possible cut flags require a human review.",
                        "measured_values": {
                            "cut_timestamps": [0.0, 4.25, 8.5],
                            "possible_flags": [
                                {"cut_time_seconds": 4.25, "estimated_change_time_seconds": 4.0}
                            ],
                            "heuristic_only": True,
                        },
                        "error_code": None,
                    },
                ],
            )
            session.add(job)
            session.commit()
            job_id = job.id

        endpoint = (
            f"/api/v1/jobs/{job_id}/film-master-checks/"
            "film_subtitle_audio_sync/verification"
        )
        self.assertEqual(
            self.editor_client.post(
                endpoint,
                json={"verified": True, "note": "Inspected the subtitle cues against speech."},
            ).status_code,
            403,
        )
        missing_note = self.client.post(endpoint, json={"verified": True, "note": " "})
        self.assertEqual(missing_note.status_code, 422)

        verified = self.client.post(
            endpoint,
            json={"verified": True, "note": "Inspected the subtitle cues against speech."},
        )
        self.assertEqual(verified.status_code, 200, verified.text)
        verified_checks = {
            check["check_id"]: check
            for check in verified.json()["check_results"]
        }
        self.assertEqual(verified_checks["film_subtitle_audio_sync"]["status"], "complete")
        self.assertEqual(verified_checks["film_caption_audio_sync"]["status"], "incomplete")
        self.assertTrue(
            verified_checks["film_subtitle_audio_sync"]["measured_values"][
                "manual_verification"
            ]["verified"]
        )

        credits_endpoint = (
            f"/api/v1/jobs/{job_id}/film-master-checks/"
            "film_credits_presence/verification"
        )
        verified_credits = self.client.post(
            credits_endpoint,
            json={
                "verified": True,
                "note": "Reviewed the ending and confirmed the expected credits are present.",
            },
        )
        self.assertEqual(verified_credits.status_code, 200, verified_credits.text)
        credits_check = next(
            check
            for check in verified_credits.json()["check_results"]
            if check["check_id"] == "film_credits_presence"
        )
        self.assertEqual(credits_check["status"], "complete")
        self.assertEqual(
            credits_check["measured_values"]["text_detected_frame_count"],
            1,
        )

        cut_endpoint = (
            f"/api/v1/jobs/{job_id}/film-master-checks/"
            "film_cut_continuity/verification"
        )
        incomplete_cuts = self.client.post(
            cut_endpoint,
            json={
                "verified": True,
                "note": "Reviewed the flagged edit.",
                "cut_reviews": [
                    {
                        "timestamp_seconds": 4.25,
                        "decision": "continuity_issue",
                        "note": "The prop changes across the cut.",
                    }
                ],
            },
        )
        self.assertEqual(incomplete_cuts.status_code, 422)
        reviewed_cuts = self.client.post(
            cut_endpoint,
            json={
                "verified": True,
                "note": "Inspected each detected edit in the master.",
                "cut_reviews": [
                    {"timestamp_seconds": 4.25, "decision": "no_issue"},
                    {
                        "timestamp_seconds": 8.5,
                        "decision": "continuity_issue",
                        "note": "The screen direction reverses without an establishing shot.",
                    },
                ],
            },
        )
        self.assertEqual(reviewed_cuts.status_code, 200, reviewed_cuts.text)
        cut_check = next(
            check
            for check in reviewed_cuts.json()["check_results"]
            if check["check_id"] == "film_cut_continuity"
        )
        self.assertEqual(cut_check["status"], "complete")
        self.assertEqual(
            len(cut_check["measured_values"]["manual_verification"]["cut_reviews"]),
            2,
        )

        revoked = self.client.post(endpoint, json={"verified": False})
        self.assertEqual(revoked.status_code, 200, revoked.text)
        revoked_check = next(
            check
            for check in revoked.json()["check_results"]
            if check["check_id"] == "film_subtitle_audio_sync"
        )
        self.assertEqual(revoked_check["status"], "incomplete")
        self.assertNotIn("manual_verification", revoked_check["measured_values"])
        audit = self.client.get("/api/v1/audit-logs")
        actions = {event["action"] for event in audit.json()["events"]}
        self.assertIn("film.master_check.verified", actions)
        self.assertIn("film.master_check.unverified", actions)

    def test_film_scene_split_preview_requires_consent_and_preserves_pts(self) -> None:
        project = self.client.post(
            "/api/v1/projects",
            headers={"Idempotency-Key": "film-split-project-0001"},
            json={
                "name": "Edit list split fixture",
                "video_type": "feature_film",
                "objective": "Scene split",
                "audience": "Internal",
                "platform_placement": "Internal",
                "territory": "Global",
                "language": "English",
                "production_stage": "rough_cut",
            },
        )
        self.assertEqual(project.status_code, 201, project.text)
        project_id = project.json()["id"]
        endpoint = f"/api/v1/projects/{project_id}/film-scenes/split"
        payload = {
            "source_format": "edl",
            "source_text": (
                "TITLE: Fixture\n"
                "FCM: NON-DROP FRAME\n"
                "001 AX V C 00:00:10:00 00:00:12:00 01:00:00:00 01:00:02:00\n"
            ),
            "frame_rate": 24,
            "timecode_mode": "non_drop_frame",
        }
        with TestClient(app) as anonymous:
            self.assertEqual(anonymous.post(endpoint, json=payload).status_code, 401)
        self.assertEqual(
            self.other_client.post(endpoint, json=payload).status_code,
            404,
        )
        missing_consent = self.client.post(endpoint, json=payload)
        self.assertEqual(missing_consent.status_code, 409, missing_consent.text)

        consent = self.client.put(
            f"/api/v1/projects/{project_id}/film-consent",
            json={
                "footage_destination": "Project storage",
                "retention_period": "30 days",
                "authorized_viewers": ["producer", "director"],
                "written_consent": "The project team consents to this processing.",
            },
        )
        self.assertEqual(consent.status_code, 200, consent.text)
        upload_endpoint = f"/api/v1/projects/{project_id}/film-scenes/split-upload"
        uploaded_edl = self.client.post(
            upload_endpoint,
            data={
                "source_format": "edl",
                "frame_rate": "29.97",
                "timecode_mode": "drop_frame",
            },
            files={
                "timeline_file": (
                    "fixture.edl",
                    (
                        b"FCM: DROP FRAME\n"
                        b"001 AX V C 00:01:00;02 00:01:01;02 "
                        b"00:00:00;00 00:00:01;00\n"
                    ),
                    "text/plain",
                )
            },
        )
        self.assertEqual(uploaded_edl.status_code, 200, uploaded_edl.text)
        self.assertEqual(uploaded_edl.json()["segments"][0]["source_timecode_start"], "00:01:00;02")
        self.assertEqual(uploaded_edl.json()["segments"][0]["timecode_mode"], "drop_frame")

        uploaded_otio = self.client.post(
            upload_endpoint,
            data={"source_format": "otio", "timecode_mode": "non_drop_frame"},
            files={
                "timeline_file": (
                    "fixture.otio",
                    json.dumps(
                        {
                            "OTIO_SCHEMA": "Timeline.1",
                            "tracks": {
                                "children": [
                                    {
                                        "OTIO_SCHEMA": "Track.1",
                                        "kind": "Video",
                                        "children": [
                                            {
                                                "OTIO_SCHEMA": "Clip.2",
                                                "name": "Opening",
                                                "source_range": {
                                                    "start_time": {"value": 24, "rate": 24},
                                                    "duration": {"value": 24, "rate": 24},
                                                },
                                            }
                                        ],
                                    }
                                ]
                            },
                        }
                    ).encode("utf-8"),
                    "application/json",
                )
            },
        )
        self.assertEqual(uploaded_otio.status_code, 200, uploaded_otio.text)
        self.assertEqual(uploaded_otio.json()["segments"][0]["source_timecode_start"], "00:00:01:00")

        rejected_extension = self.client.post(
            upload_endpoint,
            data={"source_format": "edl", "frame_rate": "24"},
            files={"timeline_file": ("timeline.txt", b"001 AX V C", "text/plain")},
        )
        self.assertEqual(rejected_extension.status_code, 415)
        invalid_encoding = self.client.post(
            upload_endpoint,
            data={"source_format": "edl", "frame_rate": "24"},
            files={"timeline_file": ("timeline.edl", b"\xff", "text/plain")},
        )
        self.assertEqual(invalid_encoding.status_code, 422)
        malformed_edl = self.client.post(
            upload_endpoint,
            data={"source_format": "edl", "frame_rate": "24"},
            files={"timeline_file": ("timeline.edl", b"not an EDL record", "text/plain")},
        )
        self.assertEqual(malformed_edl.status_code, 422)
        oversized_file = self.client.post(
            upload_endpoint,
            data={"source_format": "edl", "frame_rate": "24"},
            files={
                "timeline_file": (
                    "timeline.edl",
                    b"x" * (1_048_576 + 1),
                    "text/plain",
                )
            },
        )
        self.assertEqual(oversized_file.status_code, 413)

        response = self.client.post(endpoint, json=payload)

        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertFalse(body["story_order_assigned"])
        self.assertIn("not inferred", body["message"])
        self.assertEqual(body["segments"][0]["source_pts_start_seconds"], 10.0)
        self.assertEqual(body["segments"][0]["screen_time_start_seconds"], 3600.0)
        segment = body["segments"][0]
        saved_scene = self.client.put(
            f"{endpoint.rsplit('/split', 1)[0]}/{segment['scene_id']}",
            json={
                "story_order": 7,
                "screen_time_start_seconds": segment["screen_time_start_seconds"],
                "screen_time_end_seconds": segment["screen_time_end_seconds"],
                "source_pts_start_seconds": segment["source_pts_start_seconds"],
                "source_pts_end_seconds": segment["source_pts_end_seconds"],
                "source_timecode_start": segment["source_timecode_start"],
                "source_timecode_end": segment["source_timecode_end"],
                "frame_rate": segment["frame_rate"],
                "timecode_mode": segment["timecode_mode"],
            },
        )
        self.assertEqual(saved_scene.status_code, 200, saved_scene.text)
        self.assertEqual(saved_scene.json()["story_order"], 7)
        self.assertEqual(saved_scene.json()["source_timecode_start"], "00:00:10:00")
        self.assertEqual(
            self.client.put(
                f"{endpoint.rsplit('/split', 1)[0]}/without-timecode",
                json={"story_order": 8},
            ).status_code,
            200,
        )
        csv_export = self.client.get(
            f"/api/v1/projects/{project_id}/film-export?format=csv"
        )
        self.assertEqual(csv_export.status_code, 200, csv_export.text)
        csv_rows = list(csv.DictReader(StringIO(csv_export.text)))
        self.assertEqual(csv_rows[0]["source_timecode_start"], "00:00:10:00")
        self.assertEqual(csv_rows[0]["frame_rate"], "24.0")
        self.assertEqual(csv_rows[0]["shot_ids"], "[]")
        marker_export = self.client.get(
            f"/api/v1/projects/{project_id}/film-export?format=markers"
        )
        self.assertEqual(marker_export.status_code, 200, marker_export.text)
        marker_body = marker_export.json()
        self.assertEqual(len(marker_body["markers"]), 1)
        self.assertEqual(
            marker_body["markers"][0]["source_timecode_start"],
            "00:00:10:00",
        )
        self.assertEqual(marker_body["unmapped_scene_ids"], ["without-timecode"])
        audit = self.client.get("/api/v1/audit-logs")
        self.assertIn(
            "film.scenes.split_previewed",
            {event["action"] for event in audit.json()["events"]},
        )

    def test_film_job_requires_consent_before_any_asset_lookup(self) -> None:
        project_response = self.client.post(
            "/api/v1/projects",
            headers={"Idempotency-Key": "film-gate-project-0001"},
            json={
                "name": "Consent gate fixture",
                "video_type": "feature_film",
                "objective": "Scene review",
                "audience": "Internal",
                "platform_placement": "Internal",
                "territory": "Global",
                "language": "English",
                "production_stage": "rough_cut",
            },
        )
        self.assertEqual(project_response.status_code, 201, project_response.text)
        response = self.client.post(
            f"/api/v1/projects/{project_response.json()['id']}/jobs",
            headers={"Idempotency-Key": "film-job-gate-key-0001"},
            json={
                "main_asset_id": "00000000-0000-0000-0000-000000000001",
                "review_mode": "film",
            },
        )
        self.assertEqual(response.status_code, 409, response.text)
        self.assertEqual(response.json()["detail"]["code"], "FILM_CONSENT_REQUIRED")

        project_id = project_response.json()["id"]
        consent = self.client.put(
            f"/api/v1/projects/{project_id}/film-consent",
            json={
                "footage_destination": "Project storage",
                "retention_period": "30 days",
                "authorized_viewers": ["producer", "director"],
                "written_consent": "The project team consents to this processing.",
            },
        )
        self.assertEqual(consent.status_code, 200, consent.text)
        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project_id,
                idempotency_key="film-asset-key-0001",
                category="main_video",
                original_filename="long-film.mp4",
                storage_key=str(Path(test_root.name) / "long-film.mp4"),
                media_type="video/mp4",
                size_bytes=1,
                version=1,
                validated=True,
                metadata_json={"duration_seconds": 7200},
            )
            session.add(asset)
            session.add(
                FilmScene(
                    workspace_id="workspace-a",
                    project_id=project_id,
                    scene_id="scene-01",
                    story_order=0,
                    content_hash="a" * 64,
                    data_json={"summary": "A character enters."},
                )
            )
            session.commit()
            asset_id = asset.id
        estimate_response = self.client.get(
            "/api/v1/jobs/estimate?video_type=feature_film&duration_seconds=7200"
            "&review_mode=film&film_scene_count=1",
        )
        self.assertEqual(estimate_response.status_code, 200, estimate_response.text)
        self.assertGreater(estimate_response.json()["estimated_cost_micros"], 0)
        self.assertEqual(estimate_response.json()["cost_limit_micros"], 500_000)
        with patch("app.api.routes.jobs.enqueue_review", return_value="film-task-id"):
            started = self.client.post(
                f"/api/v1/projects/{project_id}/jobs",
                headers={"Idempotency-Key": "film-job-queued-key-01"},
                json={"main_asset_id": asset_id, "review_mode": "film"},
            )
        self.assertEqual(started.status_code, 202, started.text)
        self.assertGreater(started.json()["estimated_cost_micros"], 0)
        self.assertEqual(started.json()["cost_limit_micros"], 500_000)

    def test_rubric_endpoint_requires_authentication_and_returns_versioned_profiles(self) -> None:
        unauthenticated = TestClient(app)
        try:
            self.assertEqual(unauthenticated.get("/api/v1/rubrics").status_code, 401)
        finally:
            unauthenticated.close()

        response = self.client.get("/api/v1/rubrics", headers=self.auth)
        self.assertEqual(response.status_code, 200, response.text)
        profiles = {profile["rubric_id"]: profile for profile in response.json()}
        self.assertEqual(
            set(profiles),
            {
                video_type.value
                for video_type in VideoType
                if video_type is not VideoType.FEATURE_FILM
            },
        )
        self.assertEqual(profiles["meta_ad"]["version"], 1)
        self.assertEqual(sum(item["weight"] for item in profiles["meta_ad"]["criteria"]), 100)

    def test_rubric_versions_are_immutable_validated_and_audited(self) -> None:
        unauthenticated = TestClient(app)
        try:
            self.assertEqual(
                unauthenticated.post(
                    "/api/v1/rubrics/meta_ad/versions",
                    json=get_rubric_profile("meta_ad").model_dump(mode="json"),
                ).status_code,
                401,
            )
        finally:
            unauthenticated.close()

        with tempfile.TemporaryDirectory(prefix="articog-rubric-api-") as directory:
            rubric_directory = Path(directory)
            source_directory = Path(rubric_service.__file__).resolve().parents[1] / "rubrics"
            for rubric_id in rubric_service.SUPPORTED_RUBRIC_IDS:
                shutil.copyfile(
                    source_directory / f"{rubric_id}.v1.json",
                    rubric_directory / f"{rubric_id}.v1.json",
                )
            rubric_service._load_rubric_profiles.cache_clear()
            try:
                with patch.object(rubric_service, "_RUBRIC_DIRECTORY", rubric_directory):
                    submitted = get_rubric_profile("meta_ad").model_dump(mode="json")
                    submitted["criteria"][0]["weight"] -= 1
                    submitted["criteria"][1]["weight"] += 1
                    response = self.reviewer_client.post(
                        "/api/v1/rubrics/meta_ad/versions",
                        headers=self.auth,
                        json=submitted,
                    )
                    self.assertEqual(response.status_code, 201, response.text)
                    self.assertEqual(response.json()["version"], 2)
                    self.assertEqual(
                        sum(item["weight"] for item in response.json()["criteria"]),
                        100,
                    )
                    self.assertTrue((rubric_directory / "meta_ad.v1.json").is_file())
                    self.assertTrue((rubric_directory / "meta_ad.v2.json").is_file())
                    with SessionLocal() as session:
                        event = session.scalar(
                            select(models.AuditLog).where(
                                models.AuditLog.action == "rubric.version_created",
                                models.AuditLog.entity_id == "meta_ad.v2",
                            )
                        )
                        self.assertIsNotNone(event)
                        self.assertEqual(event.workspace_id, "workspace-a")
                        self.assertEqual(event.actor_user_id, self.reviewer_user_id)

                    self.assertEqual(
                        self.editor_client.post(
                            "/api/v1/rubrics/meta_ad/versions",
                            headers=self.auth,
                            json=submitted,
                        ).status_code,
                        403,
                    )
                    invalid = dict(submitted)
                    invalid["criteria"] = [dict(item) for item in submitted["criteria"]]
                    invalid["criteria"][0]["weight"] += 1
                    invalid_response = self.client.post(
                        "/api/v1/rubrics/meta_ad/versions",
                        headers=self.auth,
                        json=invalid,
                    )
                    self.assertEqual(invalid_response.status_code, 422)
                    duplicate_ids = dict(submitted)
                    duplicate_ids["criteria"] = [
                        dict(item) for item in submitted["criteria"]
                    ]
                    duplicate_ids["criteria"][1]["id"] = duplicate_ids["criteria"][0]["id"]
                    duplicate_response = self.client.post(
                        "/api/v1/rubrics/meta_ad/versions",
                        headers=self.auth,
                        json=duplicate_ids,
                    )
                    self.assertEqual(duplicate_response.status_code, 422)
            finally:
                rubric_service._load_rubric_profiles.cache_clear()

    def test_login_cookie_logout_and_login_rate_limit(self) -> None:
        client = TestClient(app)
        try:
            failed_statuses = [
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "editor@example.test", "password": "wrong-password"},
                ).status_code
                for _ in range(5)
            ]
            self.assertEqual(failed_statuses[:4], [401] * 4)
            self.assertEqual(failed_statuses[4], 429)
            self.assertEqual(
                client.post(
                    "/api/v1/auth/login",
                    json={"email": "editor@example.test", "password": TEST_PASSWORD},
                ).status_code,
                429,
            )
        finally:
            client.close()

        fresh_client = TestClient(app)
        login = fresh_client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.test", "password": TEST_PASSWORD},
        )
        self.assertEqual(login.status_code, 200, login.text)
        self.assertEqual(login.json()["user"]["role"], "admin")
        self.assertTrue(login.headers["set-cookie"].lower().find("httponly") >= 0)
        self.assertIn("samesite=lax", login.headers["set-cookie"].lower())
        self.assertEqual(fresh_client.get("/api/v1/auth/me").json()["id"], self.admin_user_id)
        self.assertEqual(fresh_client.post("/api/v1/auth/logout").status_code, 204)
        self.assertEqual(fresh_client.get("/api/v1/auth/me").status_code, 401)
        fresh_client.close()

    def test_audit_log_is_workspace_scoped_and_admin_only(self) -> None:
        admin_response = self.client.get("/api/v1/audit-logs", headers=self.auth)
        self.assertEqual(admin_response.status_code, 200, admin_response.text)
        admin_events = admin_response.json()["events"]
        self.assertTrue(any(event["action"] == "auth.login" for event in admin_events))
        self.assertTrue(all(event["actor_email"] != "other-admin@example.test" for event in admin_events))
        self.assertEqual(
            self.reviewer_client.get("/api/v1/audit-logs", headers=self.auth).status_code,
            403,
        )
        other_workspace_events = self.other_client.get("/api/v1/audit-logs").json()["events"]
        self.assertTrue(other_workspace_events)
        self.assertTrue(
            all(event["actor_email"] == "other-admin@example.test" for event in other_workspace_events)
        )

    def test_login_rejects_duplicate_email_across_workspaces(self) -> None:
        with SessionLocal() as session:
            session.add(
                User(
                    workspace_id="workspace-b",
                    email="admin@example.test",
                    display_name="Duplicate Admin",
                    password_hash=TEST_PASSWORD_HASH,
                    role="admin",
                )
            )
            session.commit()

        response = self.client.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.test", "password": TEST_PASSWORD},
        )
        self.assertEqual(response.status_code, 401, response.text)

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
        other_workspace_list = self.other_client.get(
            "/api/v1/projects",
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
        other_workspace = self.other_client.get(
            f"/api/v1/projects/{project['id']}",
        )
        self.assertEqual(other_workspace.status_code, 404)

    def test_outcome_import_snapshots_findings_for_the_exact_creative_version(self) -> None:
        project = self.create_project("outcome-snapshot-project-0001")
        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="outcome-snapshot-asset-0001",
                category="main_video",
                original_filename="review.mp4",
                storage_key=str(
                    Path(test_root.name) / "private" / "outcome-snapshot.mp4"
                ),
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
                idempotency_key="outcome-snapshot-job-0001",
                status="completed",
            )
            session.add(job)
            session.flush()
            session.add(
                Finding(
                    workspace_id="workspace-a",
                    job_id=job.id,
                    dedupe_key="outcome-snapshot-finding-0001",
                    code="OUTCOME_SNAPSHOT_TEST",
                    category="visual",
                    severity="must_fix",
                    title="Pre-release finding",
                    description="A finding attached to the reviewed version.",
                    suggested_fix="Correct the issue.",
                    confidence=0.9,
                )
            )
            asset_id = asset.id
            session.commit()

        payload = {
            "asset_id": asset_id,
            "client_id": "client-1",
            "consent": True,
            "csv_text": (
                "Account name,Reporting starts,Reporting ends,Amount spent (USD),Impressions\n"
                "Acme Ads,2025-01-01,2025-01-07,12.50,1000\n"
            ),
        }
        with patch("app.api.routes.outcomes.hash_file", return_value="a" * 64):
            response = self.client.post(
                f"/api/v1/projects/{project['id']}/outcomes/import",
                json=payload,
            )

        self.assertEqual(response.status_code, 200, response.text)
        records = response.json()["records"]
        self.assertTrue(records)
        self.assertEqual(
            records[0]["creative_version_hash"],
            creative_version_hash("a" * 64, 1),
        )
        self.assertEqual(
            records[0]["pre_release_findings"][0]["title"],
            "Pre-release finding",
        )
        with SessionLocal() as session:
            stored = session.get(OutcomeRecord, records[0]["id"])
            self.assertIsNotNone(stored)
            self.assertEqual(
                stored.pre_release_findings_json[0]["code"],
                "OUTCOME_SNAPSHOT_TEST",
            )

    def test_project_api_accepts_every_video_type_with_a_versioned_rubric(self) -> None:
        for video_type in VideoType:
            with self.subTest(video_type=video_type.value):
                response = self.client.post(
                    "/api/v1/projects",
                    headers={
                        **self.auth,
                        "Idempotency-Key": f"video-type-{video_type.value}",
                    },
                    json={
                        "name": f"Review {video_type.value}",
                        "video_type": video_type.value,
                        "objective": "Evaluate this creative",
                        "audience": "Intended viewers",
                        "platform_placement": "Test placement",
                        "territory": "Test territory",
                        "language": "English",
                        "production_stage": "rough_cut",
                    },
                )
                self.assertEqual(response.status_code, 201, response.text)
                self.assertEqual(response.json()["video_type"], video_type.value)

    def test_project_summary_and_must_fix_counts_are_workspace_scoped(self) -> None:
        completed_project = self.create_project("summary-project-completed-0001")
        queued_project = self.create_project("summary-project-queued-00001")
        failed_project = self.create_project("summary-project-failed-00001")
        no_job_project = self.create_project("summary-project-no-job-0001")
        ready_project = self.create_project("summary-project-ready-000001")
        incomplete_project = self.create_project("summary-project-incomplete-01")
        missing_creative_project = self.create_project("summary-project-no-creative-01")
        blocker_project = self.create_project("summary-project-creative-hold-01")
        other_workspace_project = self.create_project(
            "summary-project-other-workspace",
            client=self.other_client,
        )

        with SessionLocal() as session:
            for index, (project, status_value, finding_count) in enumerate(
                [
                    (completed_project, "completed", 4),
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
                    check_results_json=(
                        [
                            {
                                "check_id": check_id,
                                "status": "complete",
                                "message": "Test check result.",
                                "measured_values": {},
                                "error_code": None,
                            }
                            for check_id in (
                                "metadata",
                                "black_frames",
                                "frozen_frames",
                                "exposure_clipping",
                                "repeated_frames_cadence",
                                "flicker",
                                "silence",
                                "loudness",
                                "audio_sample_clipping",
                                "visual_safe_zone",
                            )
                        ]
                        + [
                            {
                                "check_id": "visual_review",
                                "status": "complete",
                                "message": "Visual review complete.",
                                "measured_values": {},
                                "error_code": None,
                            },
                            {
                                "check_id": "creative_effectiveness",
                                "status": "complete",
                                "message": "Creative score is 100.",
                                "measured_values": {
                                    "score": 100,
                                    "coverage": {"percent": 100, "scored_weight": 100},
                                    "stop_hold_flags": [],
                                },
                                "error_code": None,
                            },
                        ]
                        if status_value == "completed"
                        else []
                    ),
                )
                session.add(job)
                session.flush()
                for finding_index in range(finding_count):
                    finding = Finding(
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
                    session.add(finding)
                    session.flush()
                    if finding_index < 3:
                        decision = ("rejected", "intentional", "dismissed")[finding_index]
                        session.add(
                            ReviewerDecision(
                                workspace_id="workspace-a",
                                finding_id=finding.id,
                                reviewer_id="reviewer-a",
                                decision=decision,
                                comment=f"Reviewed as {decision}.",
                            )
                        )
            for index, (project, check_status, include_creative) in enumerate(
                [
                    (ready_project, "complete", True),
                    (incomplete_project, "incomplete", True),
                    (missing_creative_project, "complete", False),
                    (blocker_project, "complete", True),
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
                check_results = [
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
                        "exposure_clipping",
                        "repeated_frames_cadence",
                        "flicker",
                        "silence",
                        "loudness",
                        "audio_sample_clipping",
                        "visual_safe_zone",
                    )
                ]
                check_results.append(
                    {
                        "check_id": "visual_review",
                        "status": "complete",
                        "message": "Visual review complete.",
                        "measured_values": {},
                        "error_code": None,
                    }
                )
                check_results.extend(
                    {
                        "check_id": check_id,
                        "status": "complete",
                        "message": "Test full-video check result.",
                        "measured_values": {"verification_status": "reference_backed"},
                        "error_code": None,
                    }
                    for check_id in (
                        "visual_country_details",
                        "order_of_events",
                        "speech_lip_sync",
                        "speech_transcription",
                        "attention_risk",
                    )
                )
                if include_creative:
                    check_results.append(
                        {
                            "check_id": "creative_effectiveness",
                            "status": "complete",
                            "message": "Test creative assessment.",
                            "measured_values": {
                                "coverage": {"percent": 100, "scored_weight": 100},
                                "score": 85,
                                "stop_hold_flags": (
                                    [{"flag_id": "wrong_product"}]
                                    if project["id"] == blocker_project["id"]
                                    else []
                                ),
                            },
                            "error_code": None,
                        }
                    )
                job = ReviewJob(
                    workspace_id="workspace-a",
                    project_id=project["id"],
                    main_asset_id=asset.id,
                    idempotency_key=f"summary-job-key-{index:04}",
                    status="completed",
                    technical_status="pass",
                    stage="completed",
                    progress=100,
                    check_results_json=check_results,
                )
                session.add(job)
                if project["id"] == ready_project["id"]:
                    session.add(
                        ConsentRecord(
                            workspace_id="workspace-a",
                            project_id=project["id"],
                            consent_type="label_rights_checklist",
                            granted=True,
                            details_json={
                                "ai_generated_content": "none",
                                "ai_generated_components": [],
                                "india_asci_label": "not_applicable",
                                "india_it_rules_declaration": "not_applicable",
                                "new_york_ai_people_disclosure": "not_applicable",
                                "california_ai_performer_disclosure": "not_applicable",
                                "us_ftc_ai_testimonial": "not_applicable",
                                "music_license": "not_applicable",
                                "footage_license": "not_applicable",
                                "trademark_permission": "not_applicable",
                                "voice_consent": "not_applicable",
                                "likeness_consent": "not_applicable",
                                "stock_license": "not_applicable",
                                "model_generated_asset_rights": "not_applicable",
                                "approved_claim_evidence": "not_applicable",
                                "platform_territory_limits": "not_applicable",
                                "client_sign_off": "not_applicable",
                            },
                        )
                    )
            session.commit()

        summary_response = self.client.get("/api/v1/projects/summary", headers=self.auth)
        self.assertEqual(summary_response.status_code, 200, summary_response.text)
        self.assertEqual(
            summary_response.json(),
            {
                "total_reviews": 8,
                "fix_first": 1,
                "in_progress": 1,
                "failed": 1,
                "ready_for_review": 1,
                "must_fix_findings": 1,
            },
        )
        other_summary = self.other_client.get(
            "/api/v1/projects/summary",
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
        self.assertEqual(project_rows[completed_project["id"]]["latest_job_must_fix_count"], 1)
        self.assertTrue(project_rows[completed_project["id"]]["latest_job_has_must_fix"])
        self.assertFalse(project_rows[completed_project["id"]]["latest_job_ready_for_review"])
        self.assertEqual(project_rows[queued_project["id"]]["latest_job_must_fix_count"], 0)
        self.assertIsNone(project_rows[no_job_project["id"]]["latest_job_must_fix_count"])
        self.assertTrue(project_rows[ready_project["id"]]["latest_job_ready_for_review"])
        self.assertEqual(project_rows[ready_project["id"]]["latest_job_review_mode"], "standard")
        self.assertIsNone(project_rows[ready_project["id"]]["latest_job_delivery_qc_state"])
        self.assertFalse(project_rows[incomplete_project["id"]]["latest_job_ready_for_review"])
        self.assertFalse(project_rows[missing_creative_project["id"]]["latest_job_ready_for_review"])
        self.assertFalse(project_rows[blocker_project["id"]]["latest_job_ready_for_review"])
        self.assertNotIn(other_workspace_project["id"], project_rows)
        with SessionLocal() as session:
            ready_job = session.scalar(
                select(ReviewJob).where(ReviewJob.project_id == ready_project["id"])
            )
            self.assertIsNotNone(ready_job)
            ready_job.review_mode = "quick_scan"
            session.commit()
            ready_job_id = ready_job.id
        quick_scan_rows = {
            row["id"]: row
            for row in self.client.get("/api/v1/projects", headers=self.auth).json()
        }
        self.assertFalse(quick_scan_rows[ready_project["id"]]["latest_job_ready_for_review"])
        self.assertEqual(quick_scan_rows[ready_project["id"]]["latest_job_review_mode"], "quick_scan")
        approval_response = self.client.post(
            f"/api/v1/jobs/{ready_job_id}/approval",
            headers=self.auth,
        )
        self.assertEqual(approval_response.status_code, 409)

    def test_ready_status_requires_verified_references_rights_and_no_unresolved_gates(self) -> None:
        project = self.create_project("readiness-gates-project-0001")
        complete_rights = {
            "ai_generated_content": "none",
            "ai_generated_components": [],
            "india_asci_label": "not_applicable",
            "india_it_rules_declaration": "not_applicable",
            "new_york_ai_people_disclosure": "not_applicable",
            "california_ai_performer_disclosure": "not_applicable",
            "us_ftc_ai_testimonial": "not_applicable",
            "music_license": "not_applicable",
            "footage_license": "not_applicable",
            "trademark_permission": "not_applicable",
            "voice_consent": "not_applicable",
            "likeness_consent": "not_applicable",
            "stock_license": "not_applicable",
            "model_generated_asset_rights": "not_applicable",
            "approved_claim_evidence": "not_applicable",
            "platform_territory_limits": "not_applicable",
            "client_sign_off": "not_applicable",
        }
        check_results = [
            {
                "check_id": check_id,
                "status": "complete",
                "message": "Test check result.",
                "measured_values": {},
                "error_code": None,
            }
            for check_id in (
                "metadata",
                "black_frames",
                "frozen_frames",
                "exposure_clipping",
                "repeated_frames_cadence",
                "flicker",
                "silence",
                "loudness",
                "audio_sample_clipping",
                "visual_safe_zone",
                "visual_review",
                "visual_country_details",
                "order_of_events",
                "speech_lip_sync",
                "speech_transcription",
                "attention_risk",
            )
        ]
        check_results.extend(
            [
                {
                    "check_id": "visual_characters",
                    "status": "complete",
                    "message": "Reference not available.",
                    "measured_values": {"verification_status": "not_verified"},
                    "error_code": None,
                },
                {
                    "check_id": "creative_effectiveness",
                    "status": "complete",
                    "message": "Creative assessment complete.",
                    "measured_values": {
                        "score": 85,
                        "coverage": {"percent": 100, "scored_weight": 100},
                        "stop_hold_flags": [],
                    },
                    "error_code": None,
                },
            ]
        )

        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="readiness-gates-asset-0001",
                category="main_video",
                original_filename="review.mp4",
                storage_key=str(Path(test_root.name) / "readiness-gates.mp4"),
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
                idempotency_key="readiness-gates-job-000001",
                status="completed",
                technical_status="pass",
                stage="completed",
                progress=100,
                check_results_json=check_results,
            )
            session.add(job)
            session.add(
                ConsentRecord(
                    workspace_id="workspace-a",
                    project_id=project["id"],
                    consent_type="label_rights_checklist",
                    granted=True,
                    details_json=complete_rights,
                )
            )
            session.commit()
            job_id = job.id

        def readiness() -> tuple[dict, dict]:
            projects = self.client.get("/api/v1/projects", headers=self.auth)
            summary = self.client.get("/api/v1/projects/summary", headers=self.auth)
            self.assertEqual(projects.status_code, 200, projects.text)
            self.assertEqual(summary.status_code, 200, summary.text)
            return next(row for row in projects.json() if row["id"] == project["id"]), summary.json()

        project_row, summary = readiness()
        self.assertFalse(project_row["latest_job_ready_for_review"])
        self.assertEqual(project_row["latest_job_not_verified_checks"], ["visual_characters"])
        self.assertEqual(summary["ready_for_review"], 0)
        approval = self.client.post(
            f"/api/v1/jobs/{job_id}/approval",
            headers=self.auth,
        )
        self.assertEqual(approval.status_code, 409)
        self.assertEqual(
            approval.json()["detail"]["code"],
            "REVIEW_NOT_READY",
        )
        self.assertIn(
            "visual_characters",
            approval.json()["detail"]["incomplete_checks"],
        )

        with SessionLocal() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            job.check_results_json = [
                {
                    **result,
                    "measured_values": {"verification_status": "verified"},
                }
                if result["check_id"] == "visual_characters"
                else result
                for result in job.check_results_json
            ]
            consent = session.scalar(
                select(ConsentRecord).where(
                    ConsentRecord.workspace_id == "workspace-a",
                    ConsentRecord.project_id == project["id"],
                    ConsentRecord.consent_type == "label_rights_checklist",
                )
            )
            self.assertIsNotNone(consent)
            session.delete(consent)
            session.commit()
        project_row, summary = readiness()
        self.assertFalse(project_row["latest_job_label_rights_complete"])
        self.assertFalse(project_row["latest_job_ready_for_review"])
        self.assertEqual(summary["ready_for_review"], 0)

        with SessionLocal() as session:
            session.add(
                ConsentRecord(
                    workspace_id="workspace-a",
                    project_id=project["id"],
                    consent_type="label_rights_checklist",
                    granted=True,
                    details_json=complete_rights,
                )
            )
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            job.check_results_json = [
                {
                    **result,
                    "measured_values": {
                        **result["measured_values"],
                        "stop_hold_flags": [{"flag_id": "hold"}],
                    },
                }
                if result["check_id"] == "creative_effectiveness"
                else result
                for result in job.check_results_json
            ]
            session.commit()
        project_row, summary = readiness()
        self.assertTrue(project_row["latest_job_creative_has_stop_hold"])
        self.assertFalse(project_row["latest_job_ready_for_review"])
        self.assertEqual(summary["ready_for_review"], 0)

        with SessionLocal() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            job.check_results_json = [
                {
                    **result,
                    "measured_values": {
                        **result["measured_values"],
                        "stop_hold_flags": [],
                    },
                }
                if result["check_id"] == "creative_effectiveness"
                else result
                for result in job.check_results_json
            ]
            finding = Finding(
                workspace_id="workspace-a",
                job_id=job_id,
                dedupe_key="readiness-must-fix",
                code="READINESS_MUST_FIX",
                category="visual",
                severity="must_fix",
                title="Unresolved must-fix",
                description="This must-fix remains unresolved.",
                suggested_fix="Review the finding.",
                confidence=1.0,
            )
            session.add(finding)
            session.commit()
            finding_id = finding.id
        project_row, summary = readiness()
        self.assertEqual(project_row["latest_job_must_fix_count"], 1)
        self.assertFalse(project_row["latest_job_ready_for_review"])
        self.assertEqual(summary["ready_for_review"], 0)

        with SessionLocal() as session:
            session.add(
                ReviewerDecision(
                    workspace_id="workspace-a",
                    finding_id=finding_id,
                    reviewer_id="reviewer-a",
                    decision="rejected",
                    comment="Checked against the approved brief.",
                )
            )
            session.commit()
        project_row, summary = readiness()
        self.assertEqual(project_row["latest_job_must_fix_count"], 0)
        self.assertTrue(project_row["latest_job_ready_for_review"])
        self.assertEqual(summary["ready_for_review"], 1)

        with SessionLocal() as session:
            consent = session.scalar(
                select(ConsentRecord).where(
                    ConsentRecord.workspace_id == "workspace-a",
                    ConsentRecord.project_id == project["id"],
                    ConsentRecord.consent_type == "label_rights_checklist",
                )
            )
            self.assertIsNotNone(consent)
            consent.details_json = {**consent.details_json, "music_license": "failed"}
            session.commit()
        project_row, summary = readiness()
        self.assertTrue(project_row["latest_job_label_rights_failed"])
        self.assertFalse(project_row["latest_job_ready_for_review"])
        self.assertEqual(summary["ready_for_review"], 0)

    def test_approval_is_gated_and_invalidated_by_finding_changes_and_new_versions(self) -> None:
        project = self.create_project("approval-project-key-0001")
        complete_rights = {
            "ai_generated_content": "none",
            "ai_generated_components": [],
            "india_asci_label": "not_applicable",
            "india_it_rules_declaration": "not_applicable",
            "new_york_ai_people_disclosure": "not_applicable",
            "california_ai_performer_disclosure": "not_applicable",
            "us_ftc_ai_testimonial": "not_applicable",
            "music_license": "not_applicable",
            "footage_license": "not_applicable",
            "trademark_permission": "not_applicable",
            "voice_consent": "not_applicable",
            "likeness_consent": "not_applicable",
            "stock_license": "not_applicable",
            "model_generated_asset_rights": "not_applicable",
            "approved_claim_evidence": "not_applicable",
            "platform_territory_limits": "not_applicable",
            "client_sign_off": "not_applicable",
        }
        check_results = [
            {
                "check_id": check_id,
                "status": "complete",
                "message": "Test check result.",
                "measured_values": {},
                "error_code": None,
            }
            for check_id in (
                "metadata",
                "black_frames",
                "frozen_frames",
                "exposure_clipping",
                "repeated_frames_cadence",
                "flicker",
                "silence",
                "loudness",
                "audio_sample_clipping",
                "visual_safe_zone",
                "visual_review",
                "visual_safe_zone",
                "visual_country_details",
                "order_of_events",
                "speech_lip_sync",
                "speech_transcription",
                "attention_risk",
            )
        ]
        check_results.append(
            {
                "check_id": "creative_effectiveness",
                "status": "complete",
                "message": "Creative assessment complete.",
                "measured_values": {
                    "score": 85,
                    "coverage": {"percent": 100, "scored_weight": 100},
                    "stop_hold_flags": [],
                },
                "error_code": None,
            }
        )

        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="approval-main-asset-0001",
                category="main_video",
                original_filename="review.mp4",
                storage_key=str(Path(test_root.name) / "approval-review.mp4"),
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
                idempotency_key="approval-review-job-0001",
                status="completed",
                technical_status="pass",
                stage="completed",
                progress=100,
                check_results_json=check_results,
            )
            session.add(job)
            session.flush()
            finding = Finding(
                workspace_id="workspace-a",
                job_id=job.id,
                dedupe_key="approval-must-fix",
                code="APPROVAL_MUST_FIX",
                category="visual",
                severity="must_fix",
                title="Human-reviewed finding",
                description="This must-fix has already been resolved.",
                suggested_fix="Confirm the final presentation.",
                confidence=1.0,
            )
            session.add(finding)
            session.flush()
            session.add(
                ReviewerDecision(
                    workspace_id="workspace-a",
                    finding_id=finding.id,
                    reviewer_id="workspace-a",
                    decision="rejected",
                    comment="Reviewed and resolved.",
                )
            )
            session.add(
                ConsentRecord(
                    workspace_id="workspace-a",
                    project_id=project["id"],
                    consent_type="label_rights_checklist",
                    granted=True,
                    details_json=complete_rights,
                )
            )
            session.commit()
            job_id = job.id
            finding_id = finding.id

        editor_approval = self.editor_client.post(
            f"/api/v1/jobs/{job_id}/approval",
        )
        self.assertEqual(editor_approval.status_code, 403, editor_approval.text)
        with SessionLocal() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            job.technical_status = "fail"
            session.commit()
        failed_technical_approval = self.reviewer_client.post(
            f"/api/v1/jobs/{job_id}/approval",
        )
        self.assertEqual(failed_technical_approval.status_code, 409)
        with SessionLocal() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            job.technical_status = "pass"
            job.check_results_json = [
                check for check in job.check_results_json
                if check.get("check_id") != "visual_safe_zone"
            ]
            session.commit()
        missing_safe_zone_approval = self.reviewer_client.post(
            f"/api/v1/jobs/{job_id}/approval",
        )
        self.assertEqual(missing_safe_zone_approval.status_code, 409)
        with SessionLocal() as session:
            job = session.get(ReviewJob, job_id)
            self.assertIsNotNone(job)
            job.check_results_json = [
                *job.check_results_json,
                {
                    "check_id": "visual_safe_zone",
                    "status": "complete",
                    "message": "Test safe-zone check.",
                    "measured_values": {},
                    "error_code": None,
                },
            ]
            session.commit()
        reviewer_approval = self.reviewer_client.post(
            f"/api/v1/jobs/{job_id}/approval",
        )
        self.assertEqual(reviewer_approval.status_code, 200, reviewer_approval.text)
        self.assertEqual(reviewer_approval.json()["reviewer_id"], self.reviewer_user_id)

        approved = self.client.post(
            f"/api/v1/jobs/{job_id}/approval",
            headers=self.auth,
        )
        self.assertEqual(approved.status_code, 200, approved.text)
        approval_data = approved.json()
        self.assertEqual(approval_data["reviewer_id"], self.admin_user_id)
        self.assertEqual(approval_data["reviewer_name"], "Workspace Admin")
        self.assertEqual(approval_data["reviewer_email"], "admin@example.test")
        self.assertEqual(approval_data["asset_version"], 1)
        self.assertTrue(approval_data["approved_at"])
        persisted_approval = self.client.get(
            f"/api/v1/projects/{project['id']}/approval",
            headers=self.auth,
        )
        self.assertEqual(persisted_approval.status_code, 200, persisted_approval.text)
        self.assertEqual(persisted_approval.json(), approval_data)
        with SessionLocal() as session:
            stored_approval = session.scalar(
                select(models.ReviewApproval).where(
                    models.ReviewApproval.project_id == project["id"]
                )
            )
            self.assertIsNotNone(stored_approval)
            self.assertEqual(stored_approval.reviewer_user_id, self.admin_user_id)
        self.assertEqual(
            self.other_client.get(
                f"/api/v1/projects/{project['id']}/approval",
            ).status_code,
            404,
        )

        changed_finding = self.client.patch(
            f"/api/v1/findings/{finding_id}/decision",
            headers=self.auth,
            json={
                "decision": "intentional",
                "comment": "Reviewed again with the updated creative rationale.",
            },
        )
        self.assertEqual(changed_finding.status_code, 200, changed_finding.text)
        self.assertEqual(changed_finding.json()["reviewer_id"], self.admin_user_id)
        self.assertEqual(changed_finding.json()["reviewer_name"], "Workspace Admin")
        with SessionLocal() as session:
            stored_decision = session.scalar(
                select(ReviewerDecision).where(
                    ReviewerDecision.finding_id == finding_id
                )
            )
            self.assertIsNotNone(stored_decision)
            self.assertEqual(stored_decision.reviewer_user_id, self.admin_user_id)
        with SessionLocal() as session:
            audit_actions = {
                event.action
                for event in session.scalars(
                    select(models.AuditLog).where(
                        models.AuditLog.workspace_id == "workspace-a"
                    )
                ).all()
            }
        self.assertIn("review.approved", audit_actions)
        self.assertIn("finding.decision_changed", audit_actions)
        current_approval = self.client.get(
            f"/api/v1/projects/{project['id']}/approval",
            headers=self.auth,
        )
        self.assertEqual(current_approval.status_code, 200, current_approval.text)
        self.assertIsNone(current_approval.json())

        reapproved = self.client.post(
            f"/api/v1/jobs/{job_id}/approval",
            headers=self.auth,
        )
        self.assertEqual(reapproved.status_code, 200, reapproved.text)
        version_upload = self.client.post(
            f"/api/v1/projects/{project['id']}/versions",
            headers={**self.auth, "Idempotency-Key": "approval-new-version-0001"},
            files={"upload": ("new-version.mp4", b"\x00\x00\x00\x18ftypisom0000", "video/mp4")},
        )
        self.assertEqual(version_upload.status_code, 201, version_upload.text)
        self.assertEqual(version_upload.json()["version"], 2)
        invalidated = self.client.get(
            f"/api/v1/projects/{project['id']}/approval",
            headers=self.auth,
        )
        self.assertEqual(invalidated.status_code, 200, invalidated.text)
        self.assertIsNone(invalidated.json())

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
                check_results_json=[
                    {
                        "check_id": "creative_effectiveness",
                        "status": "complete",
                        "message": "Complete.",
                        "measured_values": {
                            "coverage": {
                                "percent": 85,
                                "scored_weight": 85,
                                "applicable_weight": 100,
                            }
                        },
                        "error_code": None,
                    }
                ],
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
        hidden_job = self.other_client.get(
            f"/api/v1/jobs/{job_id}",
        )
        self.assertEqual(hidden_job.status_code, 404)

    def test_creative_director_marks_persist_and_complete_brand_film_coverage(self) -> None:
        project = self.create_project("creative-director-project-01")
        with SessionLocal() as session:
            project_record = session.get(models.Project, project["id"])
            self.assertIsNotNone(project_record)
            project_record.video_type = "brand_film"
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="creative-director-asset-001",
                category="main_video",
                original_filename="brand-film.mp4",
                storage_key=str(Path(test_root.name) / "brand-film.mp4"),
                media_type="video/mp4",
                size_bytes=1,
                version=1,
                validated=True,
            )
            session.add(asset)
            session.flush()
            criteria = []
            for criterion_id, label, weight, rating, director_mark in (
                ("emotion", "Emotion", 25, None, True),
                ("story", "Story", 20, 3, False),
                ("brand_fit", "Brand fit", 20, 3, False),
                ("craft", "Craft", 20, None, True),
                ("one_memorable_idea", "One memorable idea", 10, 3, False),
                ("ending", "Ending", 5, 3, False),
            ):
                criteria.append(
                    {
                        "criterion_id": criterion_id,
                        "label": label,
                        "description": f"Description for {label}.",
                        "weight": weight,
                        "creative_director_marks": director_mark,
                        "applicable": True,
                        "not_applicable_reason": None,
                        "rating": rating,
                        "assessment_status": (
                            "awaiting_creative_director" if director_mark else "scored"
                        ),
                        "assessed_by": None if director_mark else "ai",
                        "evidence": [],
                        "suggested_fix": None if director_mark else f"Improve {label}.",
                        "question": "What should the viewer feel?" if criterion_id == "emotion" else None,
                        "moments": (
                            [{"start_seconds": 1.0, "end_seconds": 2.0, "observation": "Review this moment."}]
                            if director_mark
                            else []
                        ),
                        "assessment_error": None,
                    }
                )
            job = ReviewJob(
                workspace_id="workspace-a",
                project_id=project["id"],
                main_asset_id=asset.id,
                idempotency_key="creative-director-job-001",
                status="completed",
                stage="completed",
                progress=100,
                check_results_json=[
                    {
                        "check_id": "creative_effectiveness",
                        "status": "incomplete",
                        "message": "Creative director marks are required.",
                        "measured_values": {
                            "video_type": "brand_film",
                            "criteria": criteria,
                            "stop_hold_flags": [],
                            "assessment_issues": [],
                            "coverage": {
                                "scored_weight": 55,
                                "applicable_weight": 100,
                                "percent": 55,
                            },
                            "score": 75,
                        },
                        "error_code": "CREATIVE_ASSESSMENT_INCOMPLETE",
                    }
                ],
            )
            session.add(job)
            session.commit()
            job_id = job.id

        response = self.client.patch(
            f"/api/v1/jobs/{job_id}/creative-effectiveness",
            headers=self.auth,
            json={
                "criteria": [
                    {
                        "criterion_id": "emotion",
                        "rating": 4,
                        "not_applicable": False,
                        "suggested_fix": "Strengthen the build toward the emotional peak.",
                    },
                    {
                        "criterion_id": "craft",
                        "rating": None,
                        "not_applicable": True,
                        "reason": "Craft was outside the approved review scope.",
                    },
                ]
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "completed")
        creative_check = next(
            check
            for check in response.json()["check_results_json"]
            if check["check_id"] == "creative_effectiveness"
        )
        self.assertEqual(creative_check["status"], "complete")
        self.assertEqual(creative_check["measured_values"]["coverage"]["percent"], 100)
        self.assertEqual(creative_check["measured_values"]["coverage"]["applicable_weight"], 80)
        self.assertEqual(creative_check["measured_values"]["score"], 82.8125)
        craft = next(
            item
            for item in creative_check["measured_values"]["criteria"]
            if item["criterion_id"] == "craft"
        )
        self.assertEqual(craft["assessment_status"], "not_applicable")
        self.assertEqual(craft["not_applicable_reason"], "Craft was outside the approved review scope.")

        invalid = self.client.patch(
            f"/api/v1/jobs/{job_id}/creative-effectiveness",
            headers=self.auth,
            json={
                "criteria": [
                    {
                        "criterion_id": "craft",
                        "rating": None,
                        "not_applicable": True,
                        "reason": "   ",
                    }
                ]
            },
        )
        self.assertEqual(invalid.status_code, 422)
        hidden = self.other_client.patch(
            f"/api/v1/jobs/{job_id}/creative-effectiveness",
            json={
                "criteria": [
                    {
                        "criterion_id": "emotion",
                        "rating": 4,
                        "suggested_fix": "Review the emotional sequence.",
                    }
                ]
            },
        )
        self.assertEqual(hidden.status_code, 404)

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
        inline_signed = self.client.get(
            f"/api/v1/assets/{asset['id']}/signed-url?inline=true",
            headers=self.auth,
        )
        self.assertEqual(inline_signed.status_code, 200, inline_signed.text)
        inline_path = urlsplit(inline_signed.json()["url"])
        inline_response = self.client.get(inline_path.path + "?" + inline_path.query)
        self.assertEqual(inline_response.status_code, 200, inline_response.text)
        self.assertTrue(inline_response.headers["content-disposition"].startswith("inline;"))

        reference = self.client.post(
            f"/api/v1/projects/{project['id']}/assets",
            headers={**self.auth, "Idempotency-Key": "script-asset-key-00001"},
            data={"category": "approved_script"},
            files={"upload": ("approved.txt", b"Approved script", "text/plain")},
        )
        self.assertEqual(reference.status_code, 201, reference.text)
        reference_signed = self.client.get(
            f"/api/v1/assets/{reference.json()['id']}/signed-url",
            headers=self.auth,
        )
        self.assertEqual(reference_signed.status_code, 200, reference_signed.text)
        reference_signed_path = urlsplit(reference_signed.json()["url"])
        reference_delete = self.client.delete(
            f"/api/v1/assets/{reference.json()['id']}",
            headers={**self.auth, "X-Confirm-Delete": "yes"},
        )
        self.assertEqual(reference_delete.status_code, 204)
        missing_reference = self.client.get(
            reference_signed_path.path + "?" + reference_signed_path.query,
            headers=self.auth,
        )
        self.assertEqual(missing_reference.status_code, 404)
        with SessionLocal() as session:
            deletion = session.query(models.AssetDeletionLog).one()
            self.assertEqual(deletion.reason, "manual")
            self.assertEqual(deletion.deleted_by_user_id, self.admin_user_id)
            self.assertEqual(
                session.query(models.AuditLog).filter_by(action="asset.deleted").count(),
                1,
            )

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

        with patch(
            "app.services.ai.costs.get_settings",
            return_value=Settings(gemini_model_prices_json=""),
        ):
            missing_prices_response = self.client.get(
                "/api/v1/jobs/estimate?video_type=meta_ad&duration_seconds=10",
            )
        self.assertEqual(missing_prices_response.status_code, 503)
        self.assertIn(
            "pricing not configured",
            missing_prices_response.json()["detail"]["message"].lower(),
        )

        estimate_response = self.client.get(
            "/api/v1/jobs/estimate?video_type=meta_ad&duration_seconds=10",
        )
        self.assertEqual(estimate_response.status_code, 200, estimate_response.text)
        estimate = estimate_response.json()
        self.assertGreater(estimate["estimated_cost_micros"], 0)
        self.assertGreater(estimate["estimated_duration_seconds"], 0)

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
            self.assertGreater(job.estimated_cost_micros, 0)
            self.assertGreater(job.estimated_duration_seconds, 0)
            self.assertGreater(job.cost_limit_micros, 0)
            self.assertEqual(job.cost_currency, "USD")

        updated_rubric = get_rubric_profile("meta_ad").model_copy(update={"version": 2})
        with (
            patch("app.api.routes.jobs.get_rubric_profile", return_value=updated_rubric),
            patch("app.api.routes.jobs.enqueue_review", return_value="rubric-change-task"),
        ):
            updated_job = self.client.post(
                f"/api/v1/projects/{project['id']}/jobs",
                headers={**self.auth, "Idempotency-Key": "rubric-version-job-0001"},
                json={"main_asset_id": asset["id"]},
            )
        self.assertEqual(updated_job.status_code, 202, updated_job.text)
        self.assertEqual(updated_job.json()["rubric_version"], 2)
        with SessionLocal() as session:
            self.assertEqual(
                session.query(models.AuditLog).filter_by(action="rubric.changed").count(),
                1,
            )

        with patch("app.api.routes.jobs.enqueue_review", return_value="quick-scan-task"):
            quick_scan_job = self.client.post(
                f"/api/v1/projects/{project['id']}/jobs",
                headers={**self.auth, "Idempotency-Key": "quick-scan-job-key-0001"},
                json={"main_asset_id": asset["id"], "review_mode": "quick_scan"},
            )
        self.assertEqual(quick_scan_job.status_code, 202, quick_scan_job.text)
        self.assertEqual(quick_scan_job.json()["review_mode"], "quick_scan")
        conflicting_mode = self.client.post(
            f"/api/v1/projects/{project['id']}/jobs",
            headers={**self.auth, "Idempotency-Key": "quick-scan-job-key-0001"},
            json={"main_asset_id": asset["id"], "review_mode": "standard"},
        )
        self.assertEqual(conflicting_mode.status_code, 409)

        retained = self.client.delete(f"/api/v1/assets/{asset['id']}", headers=self.auth)
        self.assertEqual(retained.status_code, 409)

    def test_delivery_qc_requires_a_profile_and_pins_the_selected_checklist(self) -> None:
        profiles = self.client.get("/api/v1/delivery-profiles", headers=self.auth)
        self.assertEqual(profiles.status_code, 200, profiles.text)
        self.assertEqual(
            [profile["profile_id"] for profile in profiles.json()],
            ["example_film_delivery", "example_only_netflix_excerpt"],
        )

        project = self.create_project("delivery-qc-project-0001")
        with SessionLocal() as session:
            main_asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="delivery-qc-main-asset-0001",
                category="main_video",
                original_filename="master.mp4",
                storage_key=str(Path(test_root.name) / "delivery-master.mp4"),
                media_type="video/mp4",
                size_bytes=1,
                version=1,
                validated=True,
                metadata_json={"duration_seconds": 30.0},
            )
            reference_asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="delivery-qc-reference-0001",
                category="reference_master",
                original_filename="reference.mp4",
                storage_key=str(Path(test_root.name) / "delivery-reference.mp4"),
                media_type="video/mp4",
                size_bytes=1,
                version=1,
                validated=True,
                metadata_json={"duration_seconds": 30.0},
            )
            session.add_all([main_asset, reference_asset])
            session.commit()
            main_asset_id = main_asset.id
            reference_asset_id = reference_asset.id

        missing_profile = self.client.post(
            f"/api/v1/projects/{project['id']}/jobs",
            headers={**self.auth, "Idempotency-Key": "delivery-qc-missing-profile"},
            json={"main_asset_id": main_asset_id, "review_mode": "delivery_qc"},
        )
        self.assertEqual(missing_profile.status_code, 422)
        self.assertEqual(
            missing_profile.json()["detail"]["code"],
            "DELIVERY_PROFILE_REQUIRED",
        )

        with patch("app.api.routes.jobs.enqueue_review", return_value="delivery-qc-task"):
            started = self.client.post(
                f"/api/v1/projects/{project['id']}/jobs",
                headers={**self.auth, "Idempotency-Key": "delivery-qc-selected-profile"},
                json={
                    "main_asset_id": main_asset_id,
                    "review_mode": "delivery_qc",
                    "delivery_profile_id": "example_only_netflix_excerpt",
                    "reference_master_asset_id": reference_asset_id,
                },
            )
        self.assertEqual(started.status_code, 202, started.text)
        body = started.json()
        self.assertEqual(body["review_mode"], "delivery_qc")
        self.assertEqual(body["delivery_profile_id"], "example_only_netflix_excerpt")
        self.assertTrue(body["delivery_profile_json"]["example_only"])
        self.assertEqual(body["reference_master_asset_id"], reference_asset_id)
        self.assertEqual(body["estimated_cost_micros"], 0)

    def test_delivery_profiles_are_workspace_scoped_versioned_and_audited(self) -> None:
        unauthenticated = TestClient(app)
        try:
            self.assertEqual(
                unauthenticated.get("/api/v1/delivery-profiles").status_code,
                401,
            )
        finally:
            unauthenticated.close()

        payload = {
            "profile_id": "workspace_buyer",
            "buyer": "Workspace Buyer",
            "name": "Workspace delivery",
            "video": {"container": "mp4", "codec": "h264"},
            "audio": {"channels": 2},
            "captions": {"format": "srt"},
            "delivery": {"required_reports": ["qc_summary"]},
        }
        created = self.client.post(
            "/api/v1/delivery-profiles",
            headers=self.auth,
            json=payload,
        )
        self.assertEqual(created.status_code, 201, created.text)
        self.assertTrue(created.json()["workspace_managed"])
        self.assertEqual(created.json()["profile_version"], 1)
        self.assertIsNone(created.json()["video"]["frame_rate_fps"])
        profile_id = created.json()["profile_id"]

        forbidden = self.editor_client.post(
            "/api/v1/delivery-profiles",
            headers=self.auth,
            json={**payload, "profile_id": "editor_profile"},
        )
        self.assertEqual(forbidden.status_code, 403)

        hidden = self.other_client.get(
            f"/api/v1/delivery-profiles/{profile_id}",
            headers=self.auth,
        )
        self.assertEqual(hidden.status_code, 404)

        before_archive = self.client.get(
            f"/api/v1/delivery-profiles/{profile_id}",
            headers=self.auth,
        )
        self.assertEqual(before_archive.status_code, 200, before_archive.text)
        update_payload = before_archive.json()
        update_payload["video"]["codec"] = "prores"
        updated = self.client.put(
            f"/api/v1/delivery-profiles/{profile_id}",
            headers=self.auth,
            json=update_payload,
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["profile_version"], 2)
        self.assertEqual(updated.json()["video"]["codec"], "prores")

        project = self.create_project("workspace-profile-job-project-01")
        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="workspace-profile-job-asset-01",
                category="main_video",
                original_filename="master.mp4",
                storage_key=str(Path(test_root.name) / "workspace-profile-master.mp4"),
                media_type="video/mp4",
                size_bytes=1,
                version=1,
                validated=True,
                metadata_json={"duration_seconds": 30.0},
            )
            session.add(asset)
            session.commit()
            main_asset_id = asset.id
        with patch("app.api.routes.jobs.enqueue_review", return_value="custom-profile-task"):
            started = self.client.post(
                f"/api/v1/projects/{project['id']}/jobs",
                headers={**self.auth, "Idempotency-Key": "workspace-profile-job-start-01"},
                json={
                    "main_asset_id": main_asset_id,
                    "review_mode": "delivery_qc",
                    "delivery_profile_id": profile_id,
                },
            )
        self.assertEqual(started.status_code, 202, started.text)
        job_id = started.json()["id"]
        pinned_profile = started.json()["delivery_profile_json"]
        self.assertEqual(pinned_profile["profile_version"], 2)
        self.assertEqual(pinned_profile["video"]["codec"], "prores")

        with SessionLocal() as session:
            events = session.scalars(
                select(models.AuditLog).where(
                    models.AuditLog.entity_type == "delivery_profile",
                    models.AuditLog.entity_id == profile_id,
                )
            ).all()
            self.assertIn("delivery_profile.created", {event.action for event in events})
            self.assertIn("delivery_profile.version_created", {event.action for event in events})

        archived = self.client.delete(
            f"/api/v1/delivery-profiles/{profile_id}",
            headers=self.auth,
        )
        self.assertEqual(archived.status_code, 204, archived.text)
        job_after_archive = self.client.get(f"/api/v1/jobs/{job_id}", headers=self.auth)
        self.assertEqual(job_after_archive.status_code, 200, job_after_archive.text)
        self.assertEqual(
            job_after_archive.json()["delivery_profile_json"],
            pinned_profile,
        )
        self.assertEqual(
            self.client.get(
                f"/api/v1/delivery-profiles/{profile_id}",
                headers=self.auth,
            ).status_code,
            404,
        )

    def test_review_can_queue_without_prices_and_has_no_ai_budget(self) -> None:
        project = self.create_project("unpriced-review-project-0001")
        with SessionLocal() as session:
            asset = Asset(
                workspace_id="workspace-a",
                project_id=project["id"],
                idempotency_key="unpriced-review-asset-0001",
                category="main_video",
                original_filename="review.mp4",
                storage_key=str(Path(test_root.name) / "unpriced-review.mp4"),
                media_type="video/mp4",
                size_bytes=1,
                version=1,
                validated=True,
                metadata_json={"duration_seconds": 10.0},
            )
            session.add(asset)
            session.commit()
            asset_id = asset.id

        with (
            patch(
                "app.services.ai.costs.get_settings",
                return_value=Settings(gemini_model_prices_json=""),
            ),
            patch("app.api.routes.jobs.enqueue_review", return_value="unpriced-review-task"),
        ):
            response = self.client.post(
                f"/api/v1/projects/{project['id']}/jobs",
                headers={**self.auth, "Idempotency-Key": "unpriced-review-job-0001"},
                json={"main_asset_id": asset_id},
            )

        self.assertEqual(response.status_code, 202, response.text)
        self.assertIsNone(response.json()["estimated_cost_micros"])
        self.assertIsNone(response.json()["estimated_duration_seconds"])
        self.assertEqual(response.json()["cost_limit_micros"], 0)

    def test_visual_reference_and_approved_script_upload_limits(self) -> None:
        project = self.create_project("visual-input-limits-project")
        settings = SimpleNamespace(
            max_video_bytes=10,
            max_reference_bytes=10,
            max_visual_reference_file_bytes=3,
            max_approved_script_bytes=3,
            private_storage_dir=str(Path(test_root.name) / "private"),
        )
        with patch("app.services.uploads.get_settings", return_value=settings):
            reference = self.client.post(
                f"/api/v1/projects/{project['id']}/assets",
                headers={**self.auth, "Idempotency-Key": "oversized-reference-0001"},
                data={"category": "character_reference_sheets"},
                files={"upload": ("character.png", b"four", "image/png")},
            )
            script = self.client.post(
                f"/api/v1/projects/{project['id']}/assets",
                headers={**self.auth, "Idempotency-Key": "oversized-script-00001"},
                data={"category": "approved_script"},
                files={"upload": ("script.txt", b"four", "text/plain")},
            )
        self.assertEqual(reference.status_code, 413)
        self.assertEqual(script.status_code, 413)

    def test_revised_version_validation_and_review_job_stay_on_same_project(self) -> None:
        project = self.create_project("revised-version-project-0001")
        payload = b"\x00\x00\x00\x18ftypisom0000"
        initial = self.client.post(
            f"/api/v1/projects/{project['id']}/assets",
            headers={**self.auth, "Idempotency-Key": "revised-initial-asset-0001"},
            data={"category": "main_video"},
            files={"upload": ("initial.mp4", payload, "video/mp4")},
        )
        self.assertEqual(initial.status_code, 201, initial.text)

        revised = self.client.post(
            f"/api/v1/projects/{project['id']}/versions",
            headers={**self.auth, "Idempotency-Key": "revised-next-asset-00001"},
            files={"upload": ("revised.mp4", payload, "video/mp4")},
        )
        self.assertEqual(revised.status_code, 201, revised.text)
        revised_asset = revised.json()
        self.assertEqual(revised_asset["project_id"], project["id"])
        self.assertEqual(revised_asset["version"], 2)

        retried_upload = self.client.post(
            f"/api/v1/projects/{project['id']}/versions",
            headers={**self.auth, "Idempotency-Key": "revised-next-asset-00001"},
            files={"upload": ("revised.mp4", payload, "video/mp4")},
        )
        self.assertEqual(retried_upload.status_code, 201, retried_upload.text)
        self.assertEqual(retried_upload.json()["id"], revised_asset["id"])
        self.assertEqual(retried_upload.json()["version"], 2)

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
            validation = self.client.post(
                f"/api/v1/assets/{revised_asset['id']}/validate-video",
                headers=self.auth,
            )
        self.assertEqual(validation.status_code, 200, validation.text)
        self.assertTrue(validation.json()["valid"])

        with patch(
            "app.api.routes.jobs.enqueue_review",
            side_effect=RuntimeError("Queue unavailable."),
        ):
            failed_start = self.client.post(
                f"/api/v1/projects/{project['id']}/jobs",
                headers={**self.auth, "Idempotency-Key": "revised-version-job-0001"},
                json={"main_asset_id": revised_asset["id"]},
            )
        self.assertEqual(failed_start.status_code, 503, failed_start.text)
        failed_job_id = failed_start.json()["detail"]["job_id"]
        with patch("app.api.routes.jobs.enqueue_review", return_value="revised-test-task"):
            retried_job = self.client.post(
                f"/api/v1/jobs/{failed_job_id}/retry",
                headers=self.auth,
            )
        self.assertEqual(retried_job.status_code, 202, retried_job.text)
        self.assertEqual(retried_job.json()["project_id"], project["id"])
        self.assertEqual(retried_job.json()["main_asset_id"], revised_asset["id"])
        self.assertEqual(retried_job.json()["rubric_version"], 1)
        self.assertEqual(retried_job.json()["status"], "queued")
        repeated_start = self.client.post(
            f"/api/v1/projects/{project['id']}/jobs",
            headers={**self.auth, "Idempotency-Key": "revised-version-job-0001"},
            json={"main_asset_id": revised_asset["id"]},
        )
        self.assertEqual(repeated_start.status_code, 200, repeated_start.text)
        self.assertEqual(repeated_start.json()["id"], retried_job.json()["id"])

        history = self.client.get(
            f"/api/v1/projects/{project['id']}/versions",
            headers=self.auth,
        )
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(
            [version["asset"]["version"] for version in history.json()["versions"]],
            [1, 2],
        )
        self.assertEqual(history.json()["versions"][1]["job"]["id"], retried_job.json()["id"])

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

    def test_csv_export_escapes_all_formula_prefixes(self) -> None:
        for prefix in ("=", "+", "-", "@"):
            with self.subTest(prefix=prefix):
                self.assertEqual(_safe_csv_cell(f"{prefix}1+1"), f"'{prefix}1+1")
        self.assertEqual(_safe_csv_cell("ordinary text"), "ordinary text")
        self.assertEqual(_safe_csv_cell(None), "")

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
                check_results_json=[
                    {
                        "check_id": "creative_effectiveness",
                        "status": "complete",
                        "message": "Complete.",
                        "measured_values": {
                            "coverage": {
                                "percent": 85,
                                "scored_weight": 85,
                                "applicable_weight": 100,
                            }
                        },
                        "error_code": None,
                    }
                ],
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
            speech_finding = Finding(
                workspace_id="workspace-a",
                job_id=job.id,
                dedupe_key="speech-review-key-000000000000000000000000000",
                code="SPEECH_LIPSYNC_DIALOGUE_MISMATCH",
                category="review",
                severity="should_fix",
                title="Dialogue needs verification",
                description="The spoken line may differ from the approved script.",
                suggested_fix="Confirm the spoken line with a human reviewer.",
                confidence=0.82,
                human_verification_required=True,
            )
            session.add(speech_finding)
            session.flush()
            session.add(
                EvidenceRecord(
                    workspace_id="workspace-a",
                    finding_id=speech_finding.id,
                    asset_id=asset.id,
                    start_seconds=1.0,
                    end_seconds=2.0,
                    evidence_type="gemini_video_observation",
                    evidence_class="B",
                    quote_or_observation="Dialogue is audible during this interval.",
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
        speech_read = next(
            item
            for item in response.json()["findings"]
            if item["code"] == "SPEECH_LIPSYNC_DIALOGUE_MISMATCH"
        )
        self.assertEqual(finding_read["severity"], "must_fix")
        self.assertEqual(finding_read["review_status"], "open")
        self.assertEqual(
            finding_read["comparison_key"],
            "measured-check-key-00000000000000000000000000000000",
        )
        self.assertEqual(finding_read["category"], "technical")
        self.assertEqual(finding_read["rubric_version"], 1)
        self.assertEqual(finding_read["suggested_fix"], "Review the interval.")
        self.assertFalse(finding_read["ai_generated_shot"])
        self.assertIsNone(finding_read["regeneration_prompt"])
        self.assertEqual(finding_read["confidence"], 1.0)
        self.assertEqual(finding_read["evidence_coverage_count"], 1)
        self.assertEqual(finding_read["verification_status"], "not_required")
        self.assertEqual(finding_read["verification_source"], "original")
        self.assertEqual(finding_read["merged_sources"], [])
        self.assertEqual(response.json()["coverage"]["percent"], 85)
        self.assertEqual(response.json()["coverage"]["checked_weight"], 85)
        self.assertEqual(response.json()["coverage"]["applicable_weight"], 100)
        evidence = finding_read["evidence"][0]
        self.assertEqual(evidence["evidence_class"], "A")
        self.assertEqual(evidence["start_seconds"], 1.25)
        self.assertEqual(evidence["end_seconds"], 2.5)
        self.assertIn("Measured silence interval", evidence["quote_or_observation"])
        self.assertEqual(visual_read["category"], "visual")
        self.assertEqual(visual_read["evidence"][0]["evidence_class"], "B")
        self.assertEqual(speech_read["category"], "review")
        self.assertTrue(speech_read["human_verification_required"])
        self.assertEqual(visual_read["evidence"][0]["start_seconds"], 2.5)

        regeneration_path = f"/api/v1/findings/{finding_read['id']}/regeneration"
        invalid_prompt = self.reviewer_client.patch(
            regeneration_path,
            headers=self.auth,
            json={
                "ai_generated_shot": False,
                "regeneration_prompt": "Do not show this unless the shot is AI-generated.",
            },
        )
        self.assertEqual(invalid_prompt.status_code, 422)
        self.assertEqual(
            self.editor_client.patch(
                regeneration_path,
                headers=self.auth,
                json={"ai_generated_shot": True, "regeneration_prompt": "Model: Seedance"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.other_client.patch(
                regeneration_path,
                headers=self.auth,
                json={"ai_generated_shot": True, "regeneration_prompt": "Model: Seedance"},
            ).status_code,
            404,
        )
        with TestClient(app) as anonymous_client:
            self.assertEqual(
                anonymous_client.patch(
                    regeneration_path,
                    json={"ai_generated_shot": True, "regeneration_prompt": "Model: Seedance"},
                ).status_code,
                401,
            )
        prompt = (
            "Model: Seedance\nReference assets: bottle-front.png\n"
            "Constraints: Preserve logo placement; do not alter product claims."
        )
        saved_regeneration = self.reviewer_client.patch(
            regeneration_path,
            headers=self.auth,
            json={"ai_generated_shot": True, "regeneration_prompt": prompt},
        )
        self.assertEqual(saved_regeneration.status_code, 200, saved_regeneration.text)
        self.assertTrue(saved_regeneration.json()["ai_generated_shot"])
        self.assertEqual(saved_regeneration.json()["regeneration_prompt"], prompt)
        cleared_regeneration = self.reviewer_client.patch(
            regeneration_path,
            headers=self.auth,
            json={"ai_generated_shot": False},
        )
        self.assertEqual(cleared_regeneration.status_code, 200, cleared_regeneration.text)
        self.assertFalse(cleared_regeneration.json()["ai_generated_shot"])
        self.assertIsNone(cleared_regeneration.json()["regeneration_prompt"])
        saved_regeneration = self.reviewer_client.patch(
            regeneration_path,
            headers=self.auth,
            json={"ai_generated_shot": True, "regeneration_prompt": prompt},
        )
        self.assertEqual(saved_regeneration.status_code, 200, saved_regeneration.text)

        project_summary = self.client.get("/api/v1/projects", headers=self.auth).json()[0]
        self.assertEqual(project_summary["latest_job_id"], str(job_id))
        self.assertTrue(project_summary["latest_job_has_must_fix"])

        missing_reason = self.client.patch(
            f"/api/v1/findings/{finding_read['id']}/decision",
            headers=self.auth,
            json={"decision": "rejected"},
        )
        self.assertEqual(missing_reason.status_code, 422)
        blank_reason = self.client.patch(
            f"/api/v1/findings/{finding_read['id']}/decision",
            headers=self.auth,
            json={"decision": "intentional", "comment": "   "},
        )
        self.assertEqual(blank_reason.status_code, 422)
        dismissed_without_reason = self.client.patch(
            f"/api/v1/findings/{finding_read['id']}/decision",
            headers=self.auth,
            json={"decision": "dismissed"},
        )
        self.assertEqual(dismissed_without_reason.status_code, 422)

        for decision in ("accepted", "rejected", "intentional", "open"):
            payload = {"decision": decision}
            if decision in {"rejected", "intentional"}:
                payload["comment"] = f"Reason for {decision}."
            update = self.client.patch(
                f"/api/v1/findings/{finding_read['id']}/decision",
                headers=self.auth,
                json=payload,
            )
            self.assertEqual(update.status_code, 200, update.text)
            self.assertEqual(
                update.json()["comment"],
                payload.get("comment"),
            )
            current = self.client.get(
                f"/api/v1/jobs/{job_id}/findings",
                headers=self.auth,
            ).json()["findings"][0]
            self.assertEqual(current["review_status"], decision)
            self.assertEqual(current["review_comment"], payload.get("comment"))

        formula_reason = "=1+1"
        decision = self.client.patch(
            f"/api/v1/findings/{finding_read['id']}/decision",
            headers=self.auth,
            json={"decision": "dismissed", "comment": formula_reason},
        )
        self.assertEqual(decision.status_code, 200, decision.text)
        current = self.client.get(
            f"/api/v1/jobs/{job_id}/findings",
            headers=self.auth,
        ).json()["findings"]
        current_finding = next(item for item in current if item["id"] == finding_read["id"])
        self.assertEqual(current_finding["human_decision"], "dismissed")
        self.assertEqual(current_finding["review_status"], "rejected")

        json_path = f"/api/v1/jobs/{job_id}/findings/export.json"
        json_export = self.client.get(json_path, headers=self.auth)
        self.assertEqual(json_export.status_code, 200, json_export.text)
        self.assertIn("application/json", json_export.headers["content-type"])
        self.assertEqual(json_export.json()["review_mode"], "standard")
        self.assertIsNone(json_export.json()["review_mode_status"])
        self.assertIsNone(json_export.json()["delivery_qc_state"])
        json_finding = next(
            item
            for item in json_export.json()["findings"]
            if item["finding_id"] == finding_read["id"]
        )
        self.assertEqual(json_finding["category"], "technical")
        self.assertEqual(json_finding["severity"], "must_fix")
        self.assertEqual(json_finding["evidence"][0]["evidence_class"], "A")
        self.assertEqual(json_finding["evidence_coverage_count"], 1)
        self.assertEqual(json_finding["human_decision"], "dismissed")
        self.assertEqual(json_finding["human_decision_reason"], formula_reason)
        self.assertEqual(json_finding["status"], "rejected")
        self.assertTrue(json_finding["ai_generated_shot"])
        self.assertEqual(json_finding["regeneration_prompt"], prompt)

        csv_path = f"/api/v1/jobs/{job_id}/findings/export.csv"
        csv_export = self.client.get(csv_path, headers=self.auth)
        self.assertEqual(csv_export.status_code, 200, csv_export.text)
        self.assertIn("text/csv", csv_export.headers["content-type"])
        csv_rows = list(csv.DictReader(StringIO(csv_export.text)))
        self.assertEqual(csv_rows[0]["review_mode"], "standard")
        self.assertEqual(csv_rows[0]["review_mode_status"], "")
        self.assertEqual(csv_rows[0]["delivery_qc_state"], "")
        csv_finding = next(
            row for row in csv_rows if row["finding_id"] == finding_read["id"]
        )
        self.assertEqual(csv_finding["time_start_seconds"], "1.25")
        self.assertEqual(csv_finding["time_end_seconds"], "2.5")
        self.assertEqual(csv_finding["evidence_class"], "A")
        self.assertEqual(csv_finding["evidence_coverage_count"], "1")
        self.assertEqual(csv_finding["human_decision"], "dismissed")
        self.assertEqual(csv_finding["human_decision_reason"], "'=1+1")
        self.assertEqual(csv_finding["status"], "rejected")
        self.assertEqual(csv_finding["ai_generated_shot"], "True")
        self.assertEqual(csv_finding["regeneration_prompt"], prompt)

        for path in (json_path, csv_path):
            with self.subTest(path=path):
                self.assertEqual(self.other_client.get(path).status_code, 404)
                with TestClient(app) as anonymous_client:
                    self.assertEqual(anonymous_client.get(path).status_code, 401)

    def test_client_report_links_are_scoped_read_only_expiring_and_audited(self) -> None:
        job_id, finding_id = self.create_client_report_job(
            "shared",
            '=SUM(1,1)<script>alert("x")</script>',
        )
        other_job_id, _ = self.create_client_report_job(
            "unshared",
            "Other job confidential finding.",
        )
        management_path = f"/api/v1/jobs/{job_id}/client-links"

        with TestClient(app) as anonymous_client:
            self.assertEqual(anonymous_client.get(management_path).status_code, 401)
            self.assertEqual(
                anonymous_client.post(management_path, json={}).status_code,
                401,
            )

        self.assertEqual(
            self.editor_client.post(management_path, json={}).status_code,
            403,
        )
        self.assertEqual(
            self.other_client.get(management_path).status_code,
            404,
        )
        self.assertEqual(
            self.other_client.post(management_path, json={}).status_code,
            404,
        )
        self.assertEqual(
            self.reviewer_client.post(
                management_path,
                json={"expires_in_hours": 721},
            ).status_code,
            422,
        )

        created = self.reviewer_client.post(management_path, json={})
        self.assertEqual(created.status_code, 201, created.text)
        link = created.json()
        token = link["token"]
        report_path = f"/api/v1/client-reports/{token}"
        default_expiry = datetime.fromisoformat(link["expires_at"].replace("Z", "+00:00"))
        if default_expiry.tzinfo is None:
            default_expiry = default_expiry.replace(tzinfo=timezone.utc)
        self.assertGreaterEqual(
            default_expiry,
            datetime.now(timezone.utc) + timedelta(days=7) - timedelta(seconds=5),
        )
        self.assertLessEqual(
            default_expiry,
            datetime.now(timezone.utc) + timedelta(days=7, seconds=5),
        )
        self.assertEqual(
            _safe_log_path(report_path),
            "/api/v1/client-reports/[redacted]",
        )
        self.assertEqual(
            _safe_log_path(f"{report_path}/findings/export.csv"),
            "/api/v1/client-reports/[redacted]/findings/export.csv",
        )
        with SessionLocal() as session:
            stored_link = session.get(models.ClientReportLink, link["id"])
            self.assertIsNotNone(stored_link)
            self.assertNotEqual(stored_link.token_hash, token)
            self.assertEqual(len(stored_link.token_hash), 64)
            create_event = session.scalar(
                select(models.AuditLog).where(
                    models.AuditLog.action == "client_report_link.created",
                    models.AuditLog.entity_id == link["id"],
                )
            )
            self.assertIsNotNone(create_event)
            self.assertEqual(create_event.actor_user_id, self.reviewer_user_id)
            self.assertNotIn(token, json.dumps(create_event.details_json))

        share_page = self.client.get(
            report_path,
            headers={"X-Forwarded-Prefix": "/api/backend"},
        )
        self.assertEqual(share_page.status_code, 200, share_page.text)
        self.assertIn("text/html", share_page.headers["content-type"])
        self.assertIn("not approval or legal advice", share_page.text)
        self.assertIn("/api/backend/api/v1/client-reports/", share_page.text)
        self.assertIn("/findings/export.csv", share_page.text)
        self.assertNotIn("<script>", share_page.text)
        self.assertIn("&lt;script&gt;", share_page.text)
        self.assertNotIn("Private internal decision note", share_page.text)
        self.assertNotIn("Other job confidential finding", share_page.text)
        self.assertEqual(share_page.headers["cache-control"], "no-store")
        self.assertEqual(share_page.headers["referrer-policy"], "no-referrer")

        report_data = self.client.get(
            f"{report_path}/data.json",
            headers={"X-Forwarded-Prefix": "/api/backend"},
        )
        self.assertEqual(report_data.status_code, 200, report_data.text)
        self.assertEqual(report_data.headers["cache-control"], "no-store")
        self.assertEqual(report_data.headers["referrer-policy"], "no-referrer")
        data = report_data.json()
        self.assertEqual(len(data["findings"]), 1)
        self.assertEqual(data["review_mode"], "standard")
        self.assertIsNone(data["review_mode_status"])
        self.assertIsNone(data["delivery_qc_state"])
        finding = data["findings"][0]
        self.assertEqual(finding["finding_id"], finding_id)
        self.assertEqual(finding["evidence"][0]["evidence_class"], "B")
        self.assertEqual(finding["evidence"][0]["start_seconds"], 1.5)
        self.assertEqual(finding["evidence_coverage_count"], 1)
        self.assertNotIn("human_decision", finding)
        self.assertNotIn("reviewer_id", finding)
        self.assertNotIn("workspace_id", data)
        self.assertNotIn("project_id", data)
        self.assertNotIn("asset_id", json.dumps(data))
        self.assertIn("/api/backend/api/v1/client-reports/", data["exports"]["json"])

        json_export = self.client.get(f"{report_path}/findings/export.json")
        self.assertEqual(json_export.status_code, 200, json_export.text)
        self.assertEqual(json_export.json()["review_mode"], "standard")
        self.assertIsNone(json_export.json()["review_mode_status"])
        self.assertEqual(len(json_export.json()["findings"]), 1)
        self.assertNotIn("human_decision", json_export.text)
        self.assertNotIn("Other job confidential finding", json_export.text)

        csv_export = self.client.get(f"{report_path}/findings/export.csv")
        self.assertEqual(csv_export.status_code, 200, csv_export.text)
        csv_rows = list(csv.DictReader(StringIO(csv_export.text)))
        self.assertEqual(len(csv_rows), 1)
        self.assertEqual(csv_rows[0]["review_mode"], "standard")
        self.assertEqual(csv_rows[0]["finding_id"], finding_id)
        self.assertEqual(csv_rows[0]["evidence_coverage_count"], "1")
        self.assertEqual(csv_rows[0]["description"], '\'=SUM(1,1)<script>alert("x")</script>')
        self.assertNotIn("human_decision", csv_export.text)

        with TestClient(app) as anonymous_client:
            self.assertEqual(
                anonymous_client.get(f"{report_path}/data.json").status_code,
                200,
            )
            self.assertEqual(
                anonymous_client.post(report_path).status_code,
                405,
            )
            self.assertEqual(
                anonymous_client.get(f"{report_path}/decisions").status_code,
                404,
            )
            self.assertEqual(
                anonymous_client.get(f"{report_path}/uploads").status_code,
                404,
            )

        links = self.reviewer_client.get(management_path)
        self.assertEqual(links.status_code, 200, links.text)
        self.assertEqual(links.json()["links"][0]["id"], link["id"])
        self.assertNotIn("token", json.dumps(links.json()))
        self.assertEqual(
            self.client.get(f"/api/v1/jobs/{other_job_id}/client-links").status_code,
            200,
        )
        self.assertEqual(
            self.other_client.get(
                f"/api/v1/jobs/{job_id}/client-links"
            ).status_code,
            404,
        )
        self.assertEqual(
            self.other_client.delete(
                f"{management_path}/{link['id']}"
            ).status_code,
            404,
        )

        revoke_path = f"{management_path}/{link['id']}"
        self.assertEqual(self.reviewer_client.delete(revoke_path).status_code, 204)
        self.assertEqual(self.reviewer_client.delete(revoke_path).status_code, 204)
        self.assertEqual(self.client.get(report_path).status_code, 404)
        with SessionLocal() as session:
            revoke_events = session.scalars(
                select(models.AuditLog).where(
                    models.AuditLog.action == "client_report_link.revoked",
                    models.AuditLog.entity_id == link["id"],
                )
            ).all()
            self.assertEqual(len(revoke_events), 1)
            self.assertEqual(revoke_events[0].actor_user_id, self.reviewer_user_id)

    def test_client_report_links_expire_and_have_a_bounded_lifetime(self) -> None:
        job_id, _ = self.create_client_report_job("expiry", "Expiry fixture.")
        path = f"/api/v1/jobs/{job_id}/client-links"
        created = self.reviewer_client.post(
            path,
            json={"expires_in_hours": 1},
        )
        self.assertEqual(created.status_code, 201, created.text)
        expires_at = datetime.fromisoformat(created.json()["expires_at"].replace("Z", "+00:00"))
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        self.assertGreater(expires_at, datetime.now(timezone.utc))
        self.assertLessEqual(expires_at, datetime.now(timezone.utc) + timedelta(hours=1, seconds=5))

        with SessionLocal() as session:
            stored_link = session.get(models.ClientReportLink, created.json()["id"])
            stored_link.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            session.commit()
        self.assertEqual(
            self.client.get(f"/api/v1/client-reports/{created.json()['token']}").status_code,
            404,
        )

    def test_findings_report_uses_video_type_severity_mapping(self) -> None:
        job_id, finding_id = self.create_client_report_job(
            "severity",
            "Background object changes between shots.",
        )
        findings_response = self.client.get(
            f"/api/v1/jobs/{job_id}/findings",
            headers=self.auth,
        )
        self.assertEqual(findings_response.status_code, 200, findings_response.text)
        finding = next(
            item
            for item in findings_response.json()["findings"]
            if item["id"] == finding_id
        )
        self.assertEqual(finding["severity"], "can_accept")

        export = self.client.get(
            f"/api/v1/jobs/{job_id}/findings/export.json",
            headers=self.auth,
        )
        self.assertEqual(export.status_code, 200, export.text)
        exported = next(
            item for item in export.json()["findings"]
            if item["finding_id"] == finding_id
        )
        self.assertEqual(exported["severity"], "can_accept")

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
        default_guidance = {item["rule_id"]: item for item in default.json()["guidance"]}
        self.assertEqual(default_guidance["india_asci"]["status"], "check_needed")
        self.assertIn("not complete", default_guidance["india_asci"]["reason"])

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
        saved_guidance = {item["rule_id"]: item for item in saved.json()["guidance"]}
        self.assertEqual(saved_guidance["india_asci"]["status"], "likely_needed")
        self.assertEqual(saved_guidance["india_it_rules"]["status"], "likely_needed")

        failed_checklist = {**checklist, "music_license": "failed"}
        failed = self.client.patch(
            f"/api/v1/projects/{project['id']}/label-rights-checklist",
            headers=self.auth,
            json=failed_checklist,
        )
        self.assertEqual(failed.status_code, 200, failed.text)
        self.assertTrue(failed.json()["complete"])
        self.assertEqual(failed.json()["checklist"]["music_license"], "failed")
        project_row = next(
            row
            for row in self.client.get("/api/v1/projects", headers=self.auth).json()
            if row["id"] == project["id"]
        )
        self.assertTrue(project_row["latest_job_label_rights_failed"])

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
            self.assertEqual(record.details_json["music_license"], "failed")

        hidden = self.other_client.get(
            f"/api/v1/projects/{project['id']}/label-rights-checklist",
        )
        self.assertEqual(hidden.status_code, 404)
        invalid = self.client.patch(
            f"/api/v1/projects/{project['id']}/label-rights-checklist",
            headers=self.auth,
            json={"ai_generated_content": "present"},
        )
        self.assertEqual(invalid.status_code, 422)

    def test_project_retention_and_confirmed_asset_deletion_are_admin_only(self) -> None:
        project = self.create_project("retention-project-key-0001")
        denied_update = self.editor_client.patch(
            f"/api/v1/projects/{project['id']}/retention",
            json={"retention_days": 7},
        )
        self.assertEqual(denied_update.status_code, 403)
        updated = self.client.patch(
            f"/api/v1/projects/{project['id']}/retention",
            json={"retention_days": 7},
        )
        self.assertEqual(updated.status_code, 200, updated.text)
        self.assertEqual(updated.json()["retention_days"], 7)

        video = self.client.post(
            f"/api/v1/projects/{project['id']}/assets",
            headers={"Idempotency-Key": "retention-video-asset-001"},
            data={"category": "main_video"},
            files={"upload": ("retention.mp4", b"\x00\x00\x00\x18ftypisom0000", "video/mp4")},
        )
        reference = self.client.post(
            f"/api/v1/projects/{project['id']}/assets",
            headers={"Idempotency-Key": "retention-reference-001"},
            data={"category": "approved_script"},
            files={"upload": ("script.txt", b"Approved script", "text/plain")},
        )
        self.assertEqual(video.status_code, 201, video.text)
        self.assertEqual(reference.status_code, 201, reference.text)

        route = f"/api/v1/projects/{project['id']}/delete-assets"
        mismatch = self.client.post(route, json={"confirmation": "wrong"})
        self.assertEqual(mismatch.status_code, 400)
        denied_delete = self.editor_client.post(route, json={"confirmation": project["name"]})
        self.assertEqual(denied_delete.status_code, 403)
        deleted = self.client.post(route, json={"confirmation": project["name"]})
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(deleted.json()["deleted_count"], 2)

        with SessionLocal() as session:
            assets = session.scalars(
                select(Asset).where(Asset.project_id == project["id"])
            ).all()
            self.assertEqual(len(assets), 2)
            self.assertTrue(all(asset.deleted_at is not None for asset in assets))
            self.assertTrue(all(not Path(asset.storage_key).exists() for asset in assets))
            logs = session.scalars(
                select(models.AssetDeletionLog).where(
                    models.AssetDeletionLog.project_id == project["id"]
                )
            ).all()
            self.assertEqual(len(logs), 2)
            self.assertTrue(all(log.reason == "manual" for log in logs))
            self.assertTrue(all(log.deleted_by_user_id == self.admin_user_id for log in logs))

        history = self.client.get(f"/api/v1/projects/{project['id']}/deletion-log")
        self.assertEqual(history.status_code, 200, history.text)
        self.assertEqual(len(history.json()["deletions"]), 2)
        self.assertEqual(self.editor_client.get(f"/api/v1/projects/{project['id']}/deletion-log").status_code, 403)

    def test_version_history_returns_scoped_versions_and_stable_finding_keys(self) -> None:
        project = self.create_project("version-history-project-0001")
        persistent_key = "a" * 64
        fixed_key = "b" * 64
        new_key = "c" * 64
        remaining_key = "d" * 64

        with SessionLocal() as session:
            for version, findings in (
                (
                    1,
                    (
                        (persistent_key, "AUDIO_SILENCE_INTERVAL"),
                        (fixed_key, "VIDEO_BLACK_INTERVAL"),
                        (remaining_key, "AUDIO_LOUDNESS_OUT_OF_RANGE"),
                    ),
                ),
                (
                    2,
                    (
                        (persistent_key, "AUDIO_SILENCE_INTERVAL"),
                        (new_key, "VIDEO_FROZEN_INTERVAL"),
                        (remaining_key, "AUDIO_LOUDNESS_OUT_OF_RANGE"),
                    ),
                ),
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
        self.assertEqual(first_keys, {persistent_key, fixed_key, remaining_key})
        self.assertEqual(set(second_findings), {persistent_key, new_key, remaining_key})
        self.assertEqual(second_findings[persistent_key]["review_status"], "intentional")

        match = self.client.put(
            f"/api/v1/projects/{project['id']}/versions/matches",
            headers=self.auth,
            json={
                "before_version": 1,
                "after_version": 2,
                "before_finding_id": next(
                    finding["id"]
                    for finding in versions[0]["findings"]
                    if finding["comparison_key"] == persistent_key
                ),
                "after_finding_id": second_findings[persistent_key]["id"],
            },
        )
        self.assertEqual(match.status_code, 200, match.text)
        remaining_match = self.client.put(
            f"/api/v1/projects/{project['id']}/versions/matches",
            headers=self.auth,
            json={
                "before_version": 1,
                "after_version": 2,
                "before_finding_id": next(
                    finding["id"]
                    for finding in versions[0]["findings"]
                    if finding["comparison_key"] == remaining_key
                ),
                "after_finding_id": second_findings[remaining_key]["id"],
            },
        )
        self.assertEqual(remaining_match.status_code, 200, remaining_match.text)
        comparison = self.client.get(
            f"/api/v1/projects/{project['id']}/versions/compare?before=1&after=2",
            headers=self.auth,
        )
        self.assertEqual(comparison.status_code, 200, comparison.text)
        self.assertEqual(len(comparison.json()["confirmed_matches"]), 2)
        before_classifications = {
            finding["comparison_key"]: finding["version_comparison"]
            for finding in comparison.json()["before"]["findings"]
        }
        after_classifications = {
            finding["comparison_key"]: finding["version_comparison"]
            for finding in comparison.json()["after"]["findings"]
        }
        self.assertEqual(before_classifications[persistent_key], "intentional")
        self.assertEqual(before_classifications[fixed_key], "resolved")
        self.assertEqual(before_classifications[remaining_key], "remaining")
        self.assertEqual(after_classifications[persistent_key], "intentional")
        self.assertEqual(after_classifications[remaining_key], "remaining")
        self.assertEqual(after_classifications[new_key], "new")
        invalid_match = self.client.put(
            f"/api/v1/projects/{project['id']}/versions/matches",
            headers=self.auth,
            json={
                "before_version": 1,
                "after_version": 2,
                "before_finding_id": second_findings[persistent_key]["id"],
                "after_finding_id": second_findings[new_key]["id"],
            },
        )
        self.assertEqual(invalid_match.status_code, 404, invalid_match.text)
        reversed_comparison = self.client.get(
            f"/api/v1/projects/{project['id']}/versions/compare?before=2&after=1",
            headers=self.auth,
        )
        self.assertEqual(reversed_comparison.status_code, 422, reversed_comparison.text)

        hidden = self.other_client.get(
            f"/api/v1/projects/{project['id']}/versions",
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
        hidden = self.other_client.post(
            f"/api/v1/jobs/{job_id}/retry",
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
            self.responses = response if isinstance(response, list) else [response]
            self.calls = []

        async def __aenter__(self) -> "GeminiAdapterTests.Client":
            return self

        async def __aexit__(self, exception_type, exception, traceback) -> None:
            del exception_type, exception, traceback
            return None

        async def post(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            response = self.responses.pop(0)
            if isinstance(response, Exception):
                raise response
            return response

    class FilesClient:
        def __init__(self, post_responses, get_responses=None, delete_response=None) -> None:
            self.post_responses = list(post_responses)
            self.get_responses = list(get_responses or [])
            self.delete_response = delete_response or GeminiAdapterTests.Response(204)
            self.calls = []
            self.uploaded_bytes = bytearray()

        async def __aenter__(self) -> "GeminiAdapterTests.FilesClient":
            return self

        async def __aexit__(self, exception_type, exception, traceback) -> None:
            del exception_type, exception, traceback
            return None

        async def post(self, url, **kwargs):
            self.calls.append(("POST", url, kwargs))
            content = kwargs.get("content")
            if content is not None:
                async for chunk in content:
                    self.uploaded_bytes.extend(chunk)
            return self.post_responses.pop(0)

        async def get(self, url, **kwargs):
            self.calls.append(("GET", url, kwargs))
            return self.get_responses.pop(0)

        async def delete(self, url, **kwargs):
            self.calls.append(("DELETE", url, kwargs))
            return self.delete_response

    def settings(self) -> SimpleNamespace:
        return SimpleNamespace(
            gemini_api_key="test-key-never-sent",
            gemini_model="gemini-test",
            gemini_timeout_seconds=0.1,
            gemini_file_upload_timeout_seconds=1,
            gemini_file_processing_timeout_seconds=1,
            gemini_creative_timeout_seconds=1,
            gemini_max_retries=0,
            gemini_video_fps=1.0,
            gemini_media_resolution="MEDIA_RESOLUTION_LOW",
            media_resolution_for_duration=lambda duration: (
                "MEDIA_RESOLUTION_HIGH"
                if duration is not None and duration <= 30
                else "MEDIA_RESOLUTION_LOW"
            ),
            max_video_bytes=1000,
        )

    @patch("app.services.ai.gemini.before_paid_call")
    @patch("app.services.ai.gemini.get_settings")
    @patch("app.services.ai.gemini.httpx.AsyncClient")
    async def test_active_model_is_used_for_gemini_request(
        self,
        client_factory,
        settings_factory,
        _before_paid_call,
    ) -> None:
        settings_factory.return_value = self.settings()
        client = self.Client(self.Response(200, {"candidates": []}))
        client_factory.return_value = client
        model_token = set_current_model("detailed-test-model")

        try:
            with self.assertRaises(AIProviderInvalidResponse):
                await GeminiProvider().generate_findings("test prompt")
        finally:
            reset_current_model(model_token)

        self.assertEqual(
            client.calls[0][0][0],
            "https://generativelanguage.googleapis.com/v1beta/models/"
            "detailed-test-model:generateContent",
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
        self.assertEqual(parts[0]["inline_data"]["mime_type"], "image/jpeg")
        self.assertEqual(parts[0]["inline_data"]["data"], "ZnJhbWUtYnl0ZXM=")
        self.assertEqual(parts[-1]["text"], "visual review prompt")
        self.assertEqual(request["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(
            request["generationConfig"]["mediaResolution"],
            "MEDIA_RESOLUTION_LOW",
        )
        self.assertIn("evidence", request["generationConfig"]["responseSchema"]["properties"]["findings"]["items"]["properties"])

    @patch("app.services.ai.gemini.get_settings")
    @patch("app.services.ai.gemini.httpx.AsyncClient")
    async def test_labelled_reference_files_are_sent_with_video_frames(self, client_factory, settings_factory) -> None:
        settings_factory.return_value = self.settings()
        client = self.Client(
            self.Response(
                200,
                {"candidates": [{"content": {"parts": [{"text": '{"findings":[]}'}]}}]},
            )
        )
        client_factory.return_value = client
        image = ProviderImage(2.5, "image/jpeg", b"frame-bytes")
        image_reference = ProviderReference(
            "Product reference: pack.png (asset 12345678)",
            "image/png",
            data=b"reference-bytes",
        )
        script_reference = ProviderReference(
            "Approved script: approved.txt (asset abcdef12)",
            "text/plain",
            text="Show the product clearly.",
        )

        batch = await GeminiProvider().generate_findings(
            "focused review prompt",
            [image],
            [image_reference, script_reference],
        )

        parts = client.calls[0][1]["json"]["contents"][0]["parts"]
        self.assertEqual(batch.findings, [])
        self.assertEqual(parts[0]["inline_data"]["mime_type"], "image/png")
        self.assertEqual(parts[0]["inline_data"]["data"], "cmVmZXJlbmNlLWJ5dGVz")
        self.assertEqual(parts[1]["inline_data"]["mime_type"], "image/jpeg")
        self.assertIn(image_reference.label, parts[2]["text"])
        self.assertIn(script_reference.label, parts[3]["text"])
        self.assertIn("Show the product clearly.", parts[4]["text"])
        self.assertEqual(parts[-1]["text"], "focused review prompt")

    @patch("app.services.ai.gemini.before_paid_call")
    @patch("app.services.ai.gemini.get_settings")
    @patch("app.services.ai.gemini.httpx.AsyncClient")
    @patch("app.services.ai.gemini.asyncio.sleep", new_callable=AsyncMock)
    async def test_gemini_retries_429_and_503_with_exponential_backoff(
        self,
        sleep,
        client_factory,
        settings_factory,
        _before_paid_call,
    ) -> None:
        settings = self.settings()
        settings.gemini_max_retries = 2
        settings_factory.return_value = settings
        client = self.Client(
            [
                self.Response(429, headers={}),
                self.Response(503, headers={}),
                self.Response(
                    200,
                    {
                        "candidates": [
                            {"content": {"parts": [{"text": '{"findings":[]}'}]}}
                        ]
                    },
                ),
            ]
        )
        client_factory.return_value = client

        result = await GeminiProvider().generate_findings("retry test prompt")

        self.assertEqual(result.findings, [])
        self.assertEqual(len(client.calls), 3)
        self.assertEqual(
            [call.args[0] for call in sleep.await_args_list],
            [1.0, 2.0],
        )
        self.assertEqual(_before_paid_call.call_count, 3)

    @patch("app.services.ai.gemini.get_settings")
    @patch("app.services.ai.gemini.httpx.AsyncClient")
    @patch("app.services.ai.gemini.asyncio.sleep", new_callable=AsyncMock)
    async def test_creative_assessment_uploads_full_video_and_uses_files_api(
        self,
        sleep,
        client_factory,
        settings_factory,
    ) -> None:
        settings_factory.return_value = self.settings()
        client = self.FilesClient(
            [
                self.Response(200, headers={"x-goog-upload-url": "https://generativelanguage.googleapis.com/upload/test"}),
                self.Response(
                    200,
                    {
                        "file": {
                            "name": "files/test-video",
                            "uri": "https://generativelanguage.googleapis.com/v1beta/files/test-video",
                            "state": "PROCESSING",
                        }
                    },
                ),
                self.Response(
                    200,
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": (
                                                '{"criteria":[{"criterion_id":"hook","rating":3,'
                                                '"applicable":true,"evidence":[],"moments":[]}],'
                                                '"stop_hold_flags":[]}'
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                ),
            ],
            get_responses=[
                self.Response(
                    200,
                    {
                        "name": "files/test-video",
                        "uri": "https://generativelanguage.googleapis.com/v1beta/files/test-video",
                        "state": "ACTIVE",
                    },
                )
            ],
        )
        client_factory.return_value = client
        with tempfile.TemporaryDirectory(prefix="articog-gemini-video-") as directory:
            video_path = Path(directory) / "creative.mp4"
            video_path.write_bytes(b"whole-video-with-audio")
            batch = await GeminiProvider().generate_creative_assessment(
                "full video prompt",
                video_path,
            )

        self.assertIsInstance(batch, CreativeAssessmentBatch)
        self.assertEqual(batch.criteria[0]["criterion_id"], "hook")
        self.assertEqual(bytes(client.uploaded_bytes), b"whole-video-with-audio")
        self.assertEqual([call[0] for call in client.calls], ["POST", "POST", "GET", "POST", "DELETE"])
        generation_request = client.calls[3][2]["json"]
        parts = generation_request["contents"][0]["parts"]
        self.assertEqual(parts[0]["file_data"]["mime_type"], "video/mp4")
        self.assertEqual(parts[1]["text"], "full video prompt")
        self.assertEqual(
            parts[0]["file_data"],
            {
                "mime_type": "video/mp4",
                "file_uri": "https://generativelanguage.googleapis.com/v1beta/files/test-video",
            },
        )
        self.assertEqual(parts[0]["videoMetadata"]["fps"], 1.0)
        self.assertEqual(
            generation_request["generationConfig"]["mediaResolution"],
            "MEDIA_RESOLUTION_LOW",
        )
        self.assertNotIn("inline_data", parts[0])
        self.assertEqual(
            generation_request["generationConfig"]["responseMimeType"],
            "application/json",
        )
        self.assertEqual(client.calls[0][2]["headers"]["X-Goog-Upload-Command"], "start")
        self.assertEqual(client.calls[1][2]["headers"]["X-Goog-Upload-Command"], "upload, finalize")
        self.assertEqual(client.calls[-1][1], "https://generativelanguage.googleapis.com/v1beta/files/test-video")
        sleep.assert_awaited_once()

    @patch("app.services.ai.gemini.get_settings")
    @patch("app.services.ai.gemini.httpx.AsyncClient")
    async def test_full_video_reviewers_reuse_the_uploaded_file(self, client_factory, settings_factory) -> None:
        settings_factory.return_value = self.settings()
        client = self.FilesClient(
            [
                self.Response(
                    200,
                    headers={"x-goog-upload-url": "https://generativelanguage.googleapis.com/upload/test"},
                ),
                self.Response(
                    200,
                    {
                        "file": {
                            "name": "files/shared-video",
                            "uri": "https://generativelanguage.googleapis.com/v1beta/files/shared-video",
                            "state": "ACTIVE",
                        }
                    },
                ),
                self.Response(200, {"candidates": [{"content": {"parts": [{"text": '{"criteria":[],"stop_hold_flags":[]}'}]}}]}),
                self.Response(200, {"candidates": [{"content": {"parts": [{"text": '{"findings":[]}'}]}}]}),
                self.Response(200, {"candidates": [{"content": {"parts": [{"text": '{"findings":[]}'}]}}]}),
                self.Response(
                    200,
                    {
                        "candidates": [
                            {
                                "content": {
                                    "parts": [
                                        {
                                            "text": (
                                                '{"notes":['
                                                '{"dimension":"hook_timing","assessment":"unclear","start_seconds":0,"end_seconds":1,"observation":"Hook note."},'
                                                '{"dimension":"information_density","assessment":"unclear","start_seconds":1,"end_seconds":2,"observation":"Density note."},'
                                                '{"dimension":"repetitive_beats","assessment":"unclear","start_seconds":2,"end_seconds":3,"observation":"Repetition note."},'
                                                '{"dimension":"payoff","assessment":"unclear","start_seconds":3,"end_seconds":4,"observation":"Payoff note."},'
                                                '{"dimension":"share_rewatch","assessment":"unclear","start_seconds":4,"end_seconds":5,"observation":"Share note."}'
                                                ']}'
                                            )
                                        }
                                    ]
                                }
                            }
                        ]
                    },
                ),
            ],
        )
        client_factory.return_value = client
        provider = GeminiProvider()
        with tempfile.TemporaryDirectory(prefix="articog-gemini-shared-video-") as directory:
            video_path = Path(directory) / "creative.mp4"
            video_path.write_bytes(b"whole-video-with-audio")
            uploaded_video = await provider.upload_video(
                video_path,
                duration_seconds=15,
            )
            await provider.generate_creative_assessment_with_video("creative prompt", uploaded_video)
            await provider.generate_full_video_findings_with_video("order prompt", uploaded_video)
            await provider.generate_full_video_findings_with_video("speech prompt", uploaded_video)
            await provider.generate_attention_risk_with_video("attention prompt", uploaded_video)
            await provider.delete_uploaded_video(uploaded_video)

        self.assertEqual(bytes(client.uploaded_bytes), b"whole-video-with-audio")
        self.assertEqual(
            [call[0] for call in client.calls],
            ["POST", "POST", "POST", "POST", "POST", "POST", "DELETE"],
        )
        requests = [
            call[2]["json"]
            for call in client.calls
            if call[0] == "POST"
            and "json" in call[2]
            and "generationConfig" in call[2]["json"]
        ]
        self.assertEqual(len(requests), 4)
        expected_prompts = [
            "creative prompt",
            "order prompt",
            "speech prompt",
            "attention prompt",
        ]
        for request, expected_prompt in zip(requests, expected_prompts):
            parts = request["contents"][0]["parts"]
            file_part = parts[0]["file_data"]
            self.assertEqual(file_part["file_uri"], uploaded_video.file_uri)
            self.assertEqual(file_part["mime_type"], "video/mp4")
            self.assertEqual(parts[1]["text"], expected_prompt)
            self.assertEqual(
                request["generationConfig"]["mediaResolution"],
                "MEDIA_RESOLUTION_HIGH",
            )
        self.assertEqual(client.calls[-1][1], "https://generativelanguage.googleapis.com/v1beta/files/shared-video")


if __name__ == "__main__":
    unittest.main()
