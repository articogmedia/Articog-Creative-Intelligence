import asyncio
import hashlib
import logging
import re
from pathlib import Path

from celery import Celery
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Asset, EvidenceRecord, Finding, Project, ReviewJob
from app.db.session import SessionLocal
from app.schemas.reviews import AssetCategory, JobStatus
from app.services.ai.providers import FindingOutput
from app.services.ai.youtube_abcd import (
    incomplete_youtube_abcd_result,
    run_youtube_abcd_review,
)
from app.services.ai.finding_verification import similar_issue_text
from app.services.ai.creative_effectiveness import CreativeEffectivenessOutcome
from app.services.ai.costs import (
    ReviewJobCostTracker,
    cost_block_reason,
    reset_current_model,
    reset_cost_tracker,
    set_current_model,
    set_cost_tracker,
)
from app.services.ai.full_video_review import (
    FullVideoAssessmentOutcome,
    incomplete_full_video_assessment,
    run_full_video_assessments,
)
from app.services.ai.visual_review import (
    VISUAL_ASSET_CATEGORIES,
    VisualReviewOutcome,
    VisualReviewReference,
    incomplete_visual_review,
    load_approved_script,
    run_visual_review,
)
from app.services.delivery_qc import (
    DeliveryQCProfile,
    run_delivery_qc,
    run_optional_vmaf_check,
)
from app.services.film_review import run_film_review_passes
from app.services.film_edit_checks import run_film_edit_checks
from app.services.film_master_checks import run_film_master_checks
from app.services.approvals import invalidate_project_approval
from app.services.jobs.queue import create_celery_app
from app.services.media.checks import (
    TechnicalCheckResult,
    TechnicalChecksReport,
    run_technical_checks,
    serialize_check_results,
)
from app.services.retention import cleanup_expired_assets
from app.services.status_assessment import (
    derive_audience_risk,
    derive_technical_status,
)
from app.services.storage import StorageError, get_storage_backend


logger = logging.getLogger("articog.jobs")
celery_app: Celery = create_celery_app()


class ReviewCancelled(Exception):
    pass


class ReviewJobProcessingError(RuntimeError):
    def __init__(self, error_code: str, message: str) -> None:
        super().__init__(message)
        self.error_code = error_code


@celery_app.task(name="articog.retention.cleanup_expired_assets", max_retries=0)
def cleanup_expired_project_assets() -> dict[str, int | bool]:
    with SessionLocal() as session:
        result = cleanup_expired_assets(session, dry_run=False)
    logger.info(
        "Retention cleanup deleted %d of %d expired project assets.",
        result.deleted_count,
        len(result.candidates),
    )
    return {
        "dry_run": result.dry_run,
        "candidate_count": len(result.candidates),
        "deleted_count": result.deleted_count,
    }


@celery_app.task(name="articog.process_review", max_retries=0)
def process_review_job(job_id: str) -> None:
    with SessionLocal() as session:
        claim = session.execute(
            update(ReviewJob)
            .where(
                ReviewJob.id == job_id,
                ReviewJob.status == JobStatus.QUEUED.value,
            )
            .values(
                status=JobStatus.RUNNING.value,
                stage="starting",
                progress=1,
                error_code=None,
            )
        )
        session.commit()
        if claim.rowcount != 1:
            return

        job = session.get(ReviewJob, job_id)
        if job is None:
            return
        cost_tracker: ReviewJobCostTracker | None = None
        cost_context_token = None
        model_context_token = None
        try:
            model_context_token = set_current_model(
                get_settings().model_for_review_mode(job.review_mode)
            )
            project = session.scalar(
                select(Project).where(
                    Project.id == job.project_id,
                    Project.workspace_id == job.workspace_id,
                )
            )
            asset = session.scalar(
                select(Asset).where(
                    Asset.id == job.main_asset_id,
                    Asset.project_id == job.project_id,
                    Asset.workspace_id == job.workspace_id,
                    Asset.category == AssetCategory.MAIN_VIDEO.value,
                    Asset.deleted_at.is_(None),
                )
            )
            if project is None:
                raise ReviewJobProcessingError("PROJECT_NOT_FOUND", "The project is unavailable.")
            if asset is None or not asset.validated:
                raise ReviewJobProcessingError("VIDEO_ASSET_NOT_VALIDATED", "The main video is not validated.")

            video_path = _private_asset_path(asset.storage_key)
            job.cost_micros = job.cost_micros or 0
            job.cost_currency = "USD"
            if job.cost_limit_micros is None:
                settings = get_settings()
                cost_limit_usd = (
                    settings.effective_gemini_film_cost_limit_usd
                    if job.review_mode == "film"
                    else settings.gemini_job_cost_limit_usd
                )
                job.cost_limit_micros = int(cost_limit_usd * 1_000_000)
            tracker_limit = job.cost_limit_micros
            if getattr(get_settings(), "ai_provider", "gemini") == "local":
                tracker_limit = max(1, tracker_limit)
            cost_tracker = ReviewJobCostTracker(session, job, tracker_limit)
            cost_context_token = set_cost_tracker(cost_tracker)

            def update_stage(stage: str, progress: int) -> None:
                session.refresh(job)
                if job.status == JobStatus.CANCELLED.value:
                    raise ReviewCancelled()
                if job.status != JobStatus.RUNNING.value:
                    raise ReviewJobProcessingError("JOB_STATE_CHANGED", "The job state changed while processing.")
                job.stage = stage
                job.progress = progress
                session.commit()

            if job.review_mode == "film":
                update_stage("film_deterministic_checks", 20)
                deterministic_film_checks = [
                    *run_film_edit_checks(video_path),
                    *run_film_master_checks(video_path, project.language),
                ]
                update_stage("film_review_passes", 30)
                session.refresh(job)
                duration_value = (
                    asset.metadata_json.get("duration_seconds")
                    if isinstance(asset.metadata_json, dict)
                    else None
                )
                duration_seconds = (
                    float(duration_value)
                    if isinstance(duration_value, (int, float))
                    and not isinstance(duration_value, bool)
                    else None
                )
                outcome = asyncio.run(
                    run_film_review_passes(
                        session,
                        job,
                        video_path,
                        duration_seconds,
                    )
                )
                job.check_results_json = [*deterministic_film_checks, *outcome.checks]
                existing_keys = set(
                    session.scalars(
                        select(Finding.dedupe_key).where(
                            Finding.workspace_id == job.workspace_id,
                            Finding.job_id == job.id,
                        )
                    ).all()
                )
                initial_finding_count = len(existing_keys)
                _save_visual_findings(
                    session,
                    job,
                    asset,
                    outcome.findings,
                    existing_keys,
                    category="review",
                )
                audience_findings = session.execute(
                    select(Finding.code, Finding.severity).where(
                        Finding.workspace_id == job.workspace_id,
                        Finding.job_id == job.id,
                    )
                ).all()
                job.audience_risk = derive_audience_risk(
                    [{"code": code, "severity": severity} for code, severity in audience_findings]
                )
                if len(existing_keys) > initial_finding_count:
                    invalidate_project_approval(session, job.workspace_id, job.project_id)
                job.status = JobStatus.INCOMPLETE.value
                job.stage = "incomplete"
                job.technical_status = "incomplete"
                job.error_code = (
                    cost_tracker.failure_code
                    if cost_tracker is not None and cost_tracker.blocked
                    else "FILM_REVIEW_PASSES_INCOMPLETE"
                )
                job.progress = 100
                session.commit()
                return

            if job.review_mode == "delivery_qc":
                update_stage("delivery_qc", 20)
                profile_data = job.delivery_profile_json
                if isinstance(profile_data, dict):
                    try:
                        profile = DeliveryQCProfile.model_validate_profile(profile_data)
                    except (ValueError, TypeError):
                        logger.exception("Stored delivery profile is invalid for review job %s.", job.id)
                        delivery_report = TechnicalChecksReport(
                            metadata={},
                            findings=[],
                            checks=[
                                TechnicalCheckResult(
                                    "delivery_profile",
                                    "incomplete",
                                    "Not verified: the pinned buyer profile is invalid.",
                                    {},
                                    "DELIVERY_PROFILE_INVALID",
                                )
                            ],
                        )
                    else:
                        delivery_metadata, delivery_checks = run_delivery_qc(video_path, profile)
                        delivery_report = TechnicalChecksReport(
                            metadata=delivery_metadata,
                            findings=[],
                            checks=delivery_checks,
                        )
                else:
                    delivery_report = TechnicalChecksReport(
                        metadata={},
                        findings=[],
                        checks=[
                            TechnicalCheckResult(
                                "delivery_profile",
                                "incomplete",
                                "Not verified: no buyer profile was pinned to this job.",
                                {},
                                "DELIVERY_PROFILE_UNAVAILABLE",
                            )
                        ],
                    )

                if job.reference_master_asset_id:
                    update_stage("delivery_vmaf", 78)
                    reference_asset = session.scalar(
                        select(Asset).where(
                            Asset.id == job.reference_master_asset_id,
                            Asset.workspace_id == job.workspace_id,
                            Asset.project_id == job.project_id,
                            Asset.category == AssetCategory.REFERENCE_MASTER.value,
                            Asset.deleted_at.is_(None),
                        )
                    )
                    if reference_asset is None or not reference_asset.validated:
                        vmaf_check = TechnicalCheckResult(
                            "delivery_vmaf",
                            "incomplete",
                            "Not verified: the supplied reference master is missing or not validated.",
                            {"reference_supplied": True, "conformant": None},
                            "REFERENCE_MASTER_UNAVAILABLE",
                        )
                    else:
                        try:
                            reference_path = _private_asset_path(reference_asset.storage_key)
                        except ReviewJobProcessingError as error:
                            vmaf_check = TechnicalCheckResult(
                                "delivery_vmaf",
                                "incomplete",
                                f"Not verified: the supplied reference master is unavailable ({error.error_code}).",
                                {"reference_supplied": True, "conformant": None},
                                error.error_code,
                            )
                        else:
                            vmaf_check = run_optional_vmaf_check(
                                video_path,
                                reference_path,
                                get_settings().media_timeout_seconds,
                            )
                            if vmaf_check is None:
                                vmaf_check = TechnicalCheckResult(
                                    "delivery_vmaf",
                                    "incomplete",
                                    "Not verified: a reference master was not available to VMAF.",
                                    {"reference_supplied": False, "conformant": None},
                                    "REFERENCE_MASTER_UNAVAILABLE",
                                )
                    delivery_report = TechnicalChecksReport(
                        metadata=delivery_report.metadata,
                        findings=delivery_report.findings,
                        checks=[*delivery_report.checks, vmaf_check],
                    )

                visual_review = incomplete_visual_review(
                    "DELIVERY_QC_ONLY",
                    "Visual AI review was not run in Delivery QC mode; buyer delivery checks are separate.",
                    project,
                )
                full_video_assessment = incomplete_full_video_assessment(
                    project,
                    job.rubric_version,
                    "DELIVERY_QC_ONLY",
                    "Creative and full-video AI reviews were not run in Delivery QC mode.",
                )
                _save_report(
                    session,
                    job,
                    asset,
                    delivery_report,
                    visual_review,
                    full_video_assessment.creative_effectiveness,
                    full_video_assessment,
                    cost_tracker,
                )
                return

            report = run_technical_checks(
                video_path,
                project.video_type,
                on_stage=update_stage,
            )
            if not any(
                check.check_id == "metadata" and check.status == "complete"
                for check in report.checks
            ):
                failed_metadata = next(
                    (check for check in report.checks if check.check_id == "metadata"),
                    None,
                )
                session.refresh(job)
                if job.status == JobStatus.CANCELLED.value:
                    return
                job.check_results_json = serialize_check_results(report.checks)
                if job.review_mode == "quick_scan":
                    job.check_results_json.extend(
                        incomplete_visual_review(
                            "QUICK_SCAN_ONLY",
                            "Not run because required video metadata is incomplete.",
                            project,
                        ).as_check_results()
                    )
                    job.check_results_json.extend(
                        incomplete_full_video_assessment(
                            project,
                            job.rubric_version,
                            "VIDEO_METADATA_INCOMPLETE",
                            "AI checks were not run because required video metadata is incomplete.",
                        ).as_check_results()
                    )
                else:
                    job.check_results_json.append(
                        {
                            "check_id": "visual_review",
                            "status": "incomplete",
                            "message": "Visual review requires complete video metadata.",
                            "measured_values": {},
                            "error_code": "VIDEO_METADATA_INCOMPLETE",
                        }
                    )
                if project.video_type == "youtube_ad":
                    job.check_results_json.append(
                        incomplete_youtube_abcd_result(
                            project.platform_placement,
                            "video metadata is incomplete.",
                        )
                    )
                job.status = JobStatus.FAILED.value
                job.stage = "metadata_incomplete"
                job.error_code = (
                    failed_metadata.error_code
                    if failed_metadata and failed_metadata.error_code
                    else "MEDIA_METADATA_INCOMPLETE"
                )
                session.commit()
                return
            if job.review_mode == "quick_scan":
                visual_review = incomplete_visual_review(
                    "QUICK_SCAN_ONLY",
                    "Visual review was not run in quick scan; it remains incomplete.",
                    project,
                )
                approved_script = None
                script_error_code = None
            else:
                update_stage("visual_review", 82)
                reference_assets = session.scalars(
                    select(Asset)
                    .where(
                        Asset.workspace_id == job.workspace_id,
                        Asset.project_id == job.project_id,
                        Asset.category.in_(VISUAL_ASSET_CATEGORIES),
                    )
                    .order_by(Asset.created_at, Asset.id)
                ).all()
                visual_references: list[VisualReviewReference] = []
                for reference_asset in reference_assets:
                    try:
                        reference_path = _private_asset_path(reference_asset.storage_key)
                    except ReviewJobProcessingError as error:
                        logger.warning(
                            "Visual reference asset %s is unavailable (%s).",
                            reference_asset.id,
                            error.error_code,
                        )
                        visual_references.append(
                            VisualReviewReference(
                                asset_id=reference_asset.id,
                                category=reference_asset.category,
                                filename=reference_asset.original_filename,
                                path=None,
                                unavailable_code="VISUAL_REFERENCE_UNAVAILABLE",
                            )
                        )
                    else:
                        visual_references.append(
                            VisualReviewReference(
                                asset_id=reference_asset.id,
                                category=reference_asset.category,
                                filename=reference_asset.original_filename,
                                path=reference_path,
                            )
                        )
                visual_review = asyncio.run(
                    run_visual_review(
                        video_path,
                        float(report.metadata["duration_seconds"]),
                        project,
                        references=visual_references,
                    )
                )
                approved_script, script_error_code = load_approved_script(
                    visual_references,
                    get_settings(),
                )
            update_stage("attention_risk" if job.review_mode == "quick_scan" else "full_video_review", 88)
            blocked_reason = cost_block_reason()
            if blocked_reason is not None:
                full_video_assessment = incomplete_full_video_assessment(
                    project,
                    job.rubric_version,
                    blocked_reason[0],
                    blocked_reason[1],
                )
            else:
                full_video_assessment = asyncio.run(
                    run_full_video_assessments(
                        video_path,
                        float(report.metadata["duration_seconds"]),
                        project,
                        approved_script,
                        script_error_code,
                        rubric_version=job.rubric_version,
                        cache_session=session,
                        workspace_id=job.workspace_id,
                        attention_risk_only=job.review_mode == "quick_scan",
                    )
                )
            additional_checks: list[dict[str, object]] = []
            if project.video_type == "youtube_ad":
                ocr_check = next(
                    (
                        check.as_check_result()
                        for check in visual_review.checks
                        if check.check_id == "on_screen_text"
                    ),
                    None,
                )
                transcript_outcome = full_video_assessment.reviewers.speech_transcription
                transcript_check = (
                    transcript_outcome.as_check_result()
                    if transcript_outcome is not None
                    else None
                )
                additional_checks.append(
                    asyncio.run(
                        run_youtube_abcd_review(
                            video_path,
                            float(report.metadata["duration_seconds"]),
                            project,
                            job,
                            ocr_check=ocr_check,
                            transcript_check=transcript_check,
                            session=session,
                            allow_model=job.review_mode != "quick_scan",
                        )
                    )
                )
            _save_report(
                session,
                job,
                asset,
                report,
                visual_review,
                full_video_assessment.creative_effectiveness,
                full_video_assessment,
                cost_tracker,
                additional_checks,
            )
        except ReviewCancelled:
            session.refresh(job)
            if job.status != JobStatus.CANCELLED.value:
                job.status = JobStatus.CANCELLED.value
                job.stage = "cancelled"
                session.commit()
        except ReviewJobProcessingError as error:
            _fail_job(session, job, error.error_code)
            logger.warning("Review job %s failed: %s", job.id, error.error_code)
        except Exception:
            logger.exception("Unexpected review-processing failure for review job %s", job.id)
            session.rollback()
            _fail_job(session, job, "REVIEW_PROCESSING_FAILED")
            raise
        finally:
            if cost_context_token is not None:
                reset_cost_tracker(cost_context_token)
            if model_context_token is not None:
                reset_current_model(model_context_token)


def _private_asset_path(storage_key: str) -> Path:
    try:
        video_path = get_storage_backend(get_settings()).local_path(storage_key)
    except StorageError as error:
        raise ReviewJobProcessingError(
            "VIDEO_ASSET_PATH_INVALID",
            "The main video path is invalid.",
        ) from error
    if not video_path.is_file():
        raise ReviewJobProcessingError("VIDEO_ASSET_CONTENT_MISSING", "The main video file is missing.")
    return video_path


def _save_report(
    session: Session,
    job: ReviewJob,
    asset: Asset,
    report: TechnicalChecksReport,
    visual_review: VisualReviewOutcome,
    creative_effectiveness: CreativeEffectivenessOutcome,
    full_video_assessment: FullVideoAssessmentOutcome,
    cost_tracker: ReviewJobCostTracker | None = None,
    additional_checks: list[dict[str, object]] | None = None,
) -> None:
    session.refresh(job)
    if job.status == JobStatus.CANCELLED.value:
        raise ReviewCancelled()
    job.check_results_json = (
        serialize_check_results(report.checks)
        + visual_review.as_check_results()
        + full_video_assessment.as_check_results()
        + [creative_effectiveness.as_check_result()]
        + (additional_checks or [])
    )
    project = session.scalar(
        select(Project).where(
            Project.id == job.project_id,
            Project.workspace_id == job.workspace_id,
        )
    )
    if project is None:
        raise ReviewJobProcessingError("PROJECT_NOT_FOUND", "The project is unavailable.")
    deterministic_findings = [
        {"code": finding.code, "severity": finding.severity.value}
        for finding in report.findings
    ]
    job.technical_status = derive_technical_status(
        job.check_results_json,
        deterministic_findings,
        video_type=project.video_type,
        review_mode=job.review_mode,
    )
    asset.metadata_json = report.metadata or None
    job.stage = "saving_findings"
    job.progress = 95
    session.commit()

    existing_keys = set(
        session.scalars(
            select(Finding.dedupe_key).where(
                Finding.workspace_id == job.workspace_id,
                Finding.job_id == job.id,
            )
        ).all()
    )
    initial_finding_count = len(existing_keys)
    for draft in report.findings:
        dedupe_key = _finding_key(draft.code, draft.start_seconds, draft.end_seconds)
        if dedupe_key in existing_keys:
            continue
        finding = Finding(
            workspace_id=job.workspace_id,
            job_id=job.id,
            dedupe_key=dedupe_key,
            code=draft.code,
            category="technical",
            severity=draft.severity.value,
            title=draft.title,
            description=draft.description,
            suggested_fix=draft.suggested_fix,
            confidence=1.0,
            human_verification_required=draft.human_verification_required,
            verification_status=(
                "incomplete"
                if draft.human_verification_required
                else "not_required"
            ),
            rubric_version=job.rubric_version,
        )
        session.add(finding)
        session.flush()
        session.add(
            EvidenceRecord(
                workspace_id=job.workspace_id,
                finding_id=finding.id,
                asset_id=asset.id,
                start_seconds=draft.start_seconds,
                end_seconds=draft.end_seconds,
                evidence_type=draft.evidence_type,
                evidence_class="A",
                quote_or_observation=draft.measured_evidence,
            )
        )
        existing_keys.add(dedupe_key)

    _save_visual_findings(session, job, asset, visual_review.findings, existing_keys)
    _save_visual_findings(
        session,
        job,
        asset,
        full_video_assessment.reviewers.findings,
        existing_keys,
        category="review",
    )
    audience_findings = session.execute(
        select(Finding.code, Finding.severity).where(
            Finding.workspace_id == job.workspace_id,
            Finding.job_id == job.id,
        )
    ).all()
    job.audience_risk = derive_audience_risk(
        [{"code": code, "severity": severity} for code, severity in audience_findings]
    )
    if len(existing_keys) > initial_finding_count:
        invalidate_project_approval(session, job.workspace_id, job.project_id)

    if cost_tracker is not None and cost_tracker.blocked:
        job.status = JobStatus.INCOMPLETE.value
        job.stage = "incomplete"
        job.error_code = cost_tracker.failure_code or "COST_LIMIT_EXCEEDED"
    elif job.review_mode == "quick_scan":
        job.status = JobStatus.INCOMPLETE.value
        job.stage = "incomplete"
        job.error_code = "QUICK_SCAN_ONLY"
    elif job.review_mode == "delivery_qc" and (
        not report.checks
        or any(check.status != "complete" for check in report.checks)
    ):
        job.status = JobStatus.INCOMPLETE.value
        job.stage = "incomplete"
        job.error_code = "DELIVERY_QC_NOT_VERIFIED"
    else:
        job.status = JobStatus.COMPLETED.value
        job.stage = "completed"
        job.error_code = None
    job.progress = 100
    session.commit()


def _save_visual_findings(
    session: Session,
    job: ReviewJob,
    asset: Asset,
    findings: list[FindingOutput],
    existing_keys: set[str],
    category: str = "visual",
) -> None:
    for draft in findings:
        first_evidence = draft.evidence[0]
        reviewer = _finding_reviewer(draft.code, category)
        reviewer_assessment = {
            "reviewer": reviewer,
            "code": draft.code,
            "severity": draft.severity.value,
            "confidence": draft.confidence,
            "title": draft.title,
            "description": draft.description,
            "suggested_fix": draft.suggested_fix,
            "start_seconds": first_evidence.start_seconds,
            "end_seconds": first_evidence.end_seconds,
            "verification_source": draft.verification_source,
        }
        dedupe_key = _finding_key(
            draft.code,
            first_evidence.start_seconds,
            first_evidence.end_seconds,
            draft.verification_source,
        )
        matching_finding = None
        for item in draft.evidence:
            matching_finding = _overlapping_finding_from_another_reviewer(
                session,
                job,
                draft.title,
                draft.description,
                item.start_seconds,
                item.end_seconds,
                reviewer,
                category,
                draft.verification_source,
            )
            if matching_finding is not None:
                break
        if matching_finding is not None:
            assessments = list(matching_finding.reviewer_assessments or [])
            if reviewer_assessment not in assessments:
                assessments.append(reviewer_assessment)
            matching_finding.reviewer_assessments = assessments
            if draft.severity.value != matching_finding.severity:
                matching_finding.human_verification_required = True
                matching_finding.verification_status = "disagreed"
            for item in draft.evidence:
                if not any(
                    existing.reviewer == reviewer
                    and existing.start_seconds == item.start_seconds
                    and existing.end_seconds == item.end_seconds
                    and existing.quote_or_observation == item.quote_or_observation
                    for existing in matching_finding.evidence
                ):
                    session.add(
                        EvidenceRecord(
                            workspace_id=job.workspace_id,
                            finding_id=matching_finding.id,
                            asset_id=asset.id,
                            start_seconds=item.start_seconds,
                            end_seconds=item.end_seconds,
                            evidence_type=item.evidence_type,
                            evidence_class=item.evidence_class.value,
                            quote_or_observation=item.quote_or_observation,
                            reviewer=reviewer,
                        )
                    )
            if draft.verification_source == "original":
                matching_finding.merged_sources = sorted(
                    set(matching_finding.merged_sources or []) | {reviewer}
                )
            if _finding_is_stronger(draft, matching_finding):
                matching_finding.severity = draft.severity.value
                matching_finding.title = draft.title
                matching_finding.description = draft.description
                matching_finding.suggested_fix = draft.suggested_fix
                matching_finding.confidence = draft.confidence
            matching_finding.human_verification_required = (
                matching_finding.human_verification_required
                or draft.human_verification_required
            )
            matching_finding.speech_language = (
                draft.speech_language or matching_finding.speech_language
            )
            if (
                draft.verification_status != "not_required"
                and matching_finding.verification_status != "disagreed"
            ):
                matching_finding.verification_status = draft.verification_status
            existing_keys.add(dedupe_key)
            continue
        if dedupe_key in existing_keys:
            continue
        finding = Finding(
            workspace_id=job.workspace_id,
            job_id=job.id,
            dedupe_key=dedupe_key,
            code=draft.code,
            category=category,
            severity=draft.severity.value,
            title=draft.title,
            description=draft.description,
            suggested_fix=draft.suggested_fix,
            confidence=draft.confidence,
            human_verification_required=draft.human_verification_required,
            speech_language=draft.speech_language,
            merged_sources=[reviewer] if draft.verification_source == "original" else [],
            reviewer_assessments=[reviewer_assessment],
            verification_status=draft.verification_status,
            verification_source=draft.verification_source,
            rubric_version=job.rubric_version,
        )
        session.add(finding)
        session.flush()
        for item in draft.evidence:
            session.add(
                EvidenceRecord(
                    workspace_id=job.workspace_id,
                    finding_id=finding.id,
                    asset_id=asset.id,
                    start_seconds=item.start_seconds,
                    end_seconds=item.end_seconds,
                    evidence_type=item.evidence_type,
                    evidence_class=item.evidence_class.value,
                    quote_or_observation=item.quote_or_observation,
                    reviewer=reviewer,
                )
            )
        existing_keys.add(dedupe_key)


def _overlapping_finding_from_another_reviewer(
    session: Session,
    job: ReviewJob,
    title: str,
    description: str,
    start_seconds: float,
    end_seconds: float,
    reviewer: str,
    category: str,
    verification_source: str,
) -> Finding | None:
    if verification_source == "second_pass":
        return None
    session.flush()
    candidates = session.scalars(
        select(Finding)
        .join(EvidenceRecord, EvidenceRecord.finding_id == Finding.id)
        .where(
            Finding.workspace_id == job.workspace_id,
            Finding.job_id == job.id,
            Finding.category == category,
            Finding.verification_source == "original",
            EvidenceRecord.start_seconds <= end_seconds,
            EvidenceRecord.end_seconds >= start_seconds,
        )
        .order_by(Finding.created_at, Finding.id)
    ).unique().all()
    return next(
        (
            candidate
            for candidate in candidates
            if similar_issue_text(
                f"{candidate.title} {candidate.description}",
                f"{title} {description}",
            )
            and any(
                item.reviewer is not None
                and item.reviewer != reviewer
                and item.start_seconds <= end_seconds
                and item.end_seconds >= start_seconds
                for item in candidate.evidence
            )
        ),
        None,
    )


def _normalized_issue(value: str) -> str:
    return re.sub(r"\W+", " ", value.casefold()).strip()


def _finding_reviewer(code: str, category: str) -> str:
    prefixes = {
        "FILM_STORY_": "Film story pass",
        "FILM_SHOT_": "Film scene and shot pass",
        "VISUAL_CHARACTERS_": "Visual: characters",
        "VISUAL_PRODUCT_BRAND_": "Visual: product and brand",
        "VISUAL_OBJECTS_": "Visual: objects",
        "VISUAL_HANDS_CONTACT_": "Visual: hands and contact",
        "VISUAL_PLACE_LIGHT_": "Visual: place and light",
        "VISUAL_VISIBLE_TEXT_": "Visual: visible text",
        "VISUAL_COUNTRY_DETAILS_": "Visual: country details",
        "ORDER_OF_EVENTS_": "Full video: order of events",
        "SPEECH_LIPSYNC_": "Full video: speech and lip-sync",
        "SPEECH_TRANSCRIPTION_": "Local: speech transcription",
    }
    focus = next(
        (name for prefix, name in prefixes.items() if code.startswith(prefix)),
        "review findings",
    )
    return {
        "technical": "Technical checks",
        "visual": f"Visual reviewer: {focus}",
        "review": f"Full-video reviewer: {focus}",
    }.get(category, "Review")


def _finding_is_stronger(draft: FindingOutput, current: Finding) -> bool:
    severity_rank = {"can_accept": 0, "should_fix": 1, "must_fix": 2}
    draft_rank = severity_rank[draft.severity.value]
    current_rank = severity_rank[current.severity]
    return draft_rank > current_rank or (
        draft_rank == current_rank and draft.confidence > current.confidence
    )


def _finding_key(
    code: str,
    start_seconds: float,
    end_seconds: float,
    verification_source: str = "original",
) -> str:
    suffix = "" if verification_source == "original" else f":{verification_source}"
    identity = (
        f"{code}:{start_seconds:.3f}:{end_seconds:.3f}{suffix}".encode("utf-8")
    )
    return hashlib.sha256(identity).hexdigest()


def _fail_job(session: Session, job: ReviewJob, error_code: str) -> None:
    session.refresh(job)
    if job.status == JobStatus.CANCELLED.value:
        return
    job.status = JobStatus.FAILED.value
    job.stage = "failed"
    job.error_code = error_code
    session.commit()
