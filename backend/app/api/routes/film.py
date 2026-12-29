import csv
import io
import json
import math
import re
import zipfile
from xml.etree import ElementTree
from typing import Literal
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, File, Form, Header, HTTPException, Query, Response, UploadFile
from fastapi.responses import JSONResponse
from pypdf.errors import PdfReadError
from pydantic import ValidationError
from sqlalchemy import select

from app.api.deps import (
    AssetUploadDep,
    FilmConsentRecordDep,
    FilmSceneAdjudicateDep,
    FilmSceneManageDep,
    SessionDep,
    WorkspaceDep,
)
from app.core.config import get_settings
from app.core.permissions import Permission, has_permission
from app.core.security import AuthenticatedUser
from app.db.models import (
    Asset,
    ConsentRecord,
    FilmScene,
    Finding,
    Project,
    ProjectReference,
    ReviewJob,
    utc_now,
)
from app.schemas.reviews import (
    AssetCategory,
    FilmConsentRead,
    FilmContinuityConflict,
    FilmDailyFootageRead,
    FilmMasterSyncVerificationUpdate,
    FilmProcessingConsentRequest,
    FilmSceneDecisionUpdate,
    FilmSceneRead,
    FilmSceneSplitRequest,
    FilmSceneSplitResponse,
    FilmSceneUpsert,
    FilmScreenplayParseResponse,
    FilmTakeObservations,
    FilmTakeRead,
    FilmTakeVisualReviewRead,
    FilmTakeVisualReviewUpdate,
    VideoType,
)
from app.services.approvals import invalidate_project_approval
from app.services.audit import record_audit_event
from app.services.film_review import film_continuity_conflicts, film_scene_content_hash
from app.services.film_daily_footage import compare_film_takes
from app.services.film_screenplay import parse_screenplay_scenes
from app.services.film_timecodes import split_film_source
from app.services.projects import get_project
from app.services.ai.visual_review import _extract_document_text
from app.services.approvals import invalidate_project_approval
from app.services.status_assessment import derive_technical_status
from app.services.storage import StorageError
from app.services.uploads import delete_storage_file, store_upload

router = APIRouter(tags=["film review"])
FILM_CONSENT_TYPE = "film_processing_consent"
SCENE_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,120}$")
MAX_FILM_TIMELINE_BYTES = 1_048_576
FILM_GUIDANCE_PATH = Path(__file__).resolve().parents[2] / "config" / "film_review_guidance.json"


def _film_project(session: SessionDep, workspace_id: str, project_id: UUID):
    project = get_project(session, workspace_id, project_id)
    if project.video_type != VideoType.FEATURE_FILM.value:
        raise HTTPException(status_code=409, detail={"code": "FILM_PROJECT_REQUIRED"})
    return project


def _consent_record(session: SessionDep, workspace_id: str, project_id: str) -> ConsentRecord | None:
    return session.scalar(
        select(ConsentRecord).where(
            ConsentRecord.workspace_id == workspace_id,
            ConsentRecord.project_id == project_id,
            ConsentRecord.consent_type == FILM_CONSENT_TYPE,
        )
    )


def _read_consent(project_id: UUID, record: ConsentRecord) -> FilmConsentRead:
    details = record.details_json or {}
    return FilmConsentRead(
        project_id=project_id,
        footage_destination=details["footage_destination"],
        retention_period=details["retention_period"],
        authorized_viewers=details["authorized_viewers"],
        written_consent=details["written_consent"],
        approved_by=details["approved_by"],
        approved_at=record.created_at,
    )


def _read_scene(scene: FilmScene) -> FilmSceneRead:
    return FilmSceneRead(
        **scene.data_json,
        scene_id=scene.scene_id,
        content_hash=scene.content_hash,
        intentional_reason=scene.intentional_reason,
        updated_at=scene.updated_at,
    )


def _film_take_metadata(asset: Asset) -> dict | None:
    metadata = asset.metadata_json
    take = metadata.get("film_take") if isinstance(metadata, dict) else None
    if not isinstance(take, dict):
        return None
    return take


def _read_film_take(asset: Asset) -> FilmTakeRead | None:
    take = _film_take_metadata(asset)
    if take is None:
        return None
    try:
        return FilmTakeRead(
            asset_id=UUID(asset.id),
            scene_id=take["scene_id"],
            take_number=take["take_number"],
            original_filename=asset.original_filename,
            observations=FilmTakeObservations.model_validate(take.get("observations", {})),
            created_at=asset.created_at,
        )
    except (KeyError, TypeError, ValueError, ValidationError):
        return None


def _load_film_takes(
    session: SessionDep,
    workspace_id: str,
    project_id: str,
    scene_id: str,
) -> list[FilmTakeRead]:
    assets = session.scalars(
        select(Asset).where(
            Asset.workspace_id == workspace_id,
            Asset.project_id == project_id,
            Asset.deleted_at.is_(None),
            Asset.category == AssetCategory.OTHER_SUPPORTING_MATERIALS.value,
        )
    ).all()
    takes = [
        take
        for asset in assets
        if (take := _read_film_take(asset)) is not None and take.scene_id == scene_id
    ]
    return sorted(takes, key=lambda take: (take.take_number, str(take.asset_id)))


def _film_daily_footage_response(
    session: SessionDep,
    workspace_id: str,
    project_id: str,
    scene: FilmScene,
) -> FilmDailyFootageRead:
    takes = _load_film_takes(session, workspace_id, project_id, scene.scene_id)
    visual_reviews = _load_film_take_visual_reviews(
        session,
        workspace_id,
        project_id,
        scene.scene_id,
    )
    differences, checks = compare_film_takes(
        scene.scene_id,
        scene.data_json,
        takes,
        visual_reviews,
    )
    return FilmDailyFootageRead(
        scene_id=scene.scene_id,
        takes=takes,
        differences=differences,
        checks=checks,
        visual_reviews=visual_reviews,
    )


def _load_film_take_visual_reviews(
    session: SessionDep,
    workspace_id: str,
    project_id: str,
    scene_id: str,
) -> list[FilmTakeVisualReviewRead]:
    assets = session.scalars(
        select(Asset).where(
            Asset.workspace_id == workspace_id,
            Asset.project_id == project_id,
            Asset.deleted_at.is_(None),
            Asset.category == AssetCategory.OTHER_SUPPORTING_MATERIALS.value,
        )
    ).all()
    reviews: list[FilmTakeVisualReviewRead] = []
    for asset in assets:
        take = _film_take_metadata(asset)
        if take is None or take.get("scene_id") != scene_id:
            continue
        stored_reviews = take.get("visual_reviews", [])
        if not isinstance(stored_reviews, list):
            continue
        for stored_review in stored_reviews:
            try:
                reviews.append(
                    FilmTakeVisualReviewRead.model_validate(
                        {**stored_review, "take_number": take["take_number"]}
                    )
                )
            except (TypeError, ValueError, ValidationError):
                continue
    return sorted(
        reviews,
        key=lambda review: (
            review.take_number,
            review.previous_take_number or 0,
        ),
    )


def _audit(
    session: SessionDep,
    user,
    action: str,
    entity_type: str,
    entity_id: str,
    details: dict | None = None,
) -> None:
    record_audit_event(
        session,
        workspace_id=user.workspace_id,
        actor_user_id=user.user_id,
        actor_email=user.email,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        details=details,
    )


@router.get("/film-review-guidance")
def read_film_review_guidance(user: WorkspaceDep, session: SessionDep) -> dict:
    try:
        guidance = json.loads(FILM_GUIDANCE_PATH.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "FILM_GUIDANCE_UNAVAILABLE",
                "message": "Film review guidance could not be loaded.",
            },
        ) from error
    _audit(session, user, "film.guidance.read", "film_guidance", "film_review_guidance")
    session.commit()
    return guidance


@router.put(
    "/projects/{project_id}/film-consent",
    response_model=FilmConsentRead,
)
def record_film_consent(
    project_id: UUID,
    payload: FilmProcessingConsentRequest,
    user: FilmConsentRecordDep,
    session: SessionDep,
) -> FilmConsentRead:
    project = _film_project(session, user.workspace_id, project_id)
    record = _consent_record(session, user.workspace_id, project.id)
    details = {
        **payload.model_dump(mode="json"),
        "approved_by": user.display_name,
        "recorded_by_user_id": user.user_id,
    }
    if record is None:
        record = ConsentRecord(
            workspace_id=user.workspace_id,
            project_id=project.id,
            consent_type=FILM_CONSENT_TYPE,
            granted=True,
            details_json=details,
        )
        session.add(record)
    else:
        from app.db.models import utc_now

        record.granted = True
        record.details_json = details
        record.created_at = utc_now()
    invalidate_project_approval(session, user.workspace_id, project.id)
    _audit(
        session,
        user,
        "film.consent.recorded",
        "film_consent",
        project.id,
        {"authorized_viewer_count": len(payload.authorized_viewers)},
    )
    session.commit()
    session.refresh(record)
    return _read_consent(project_id, record)


@router.get(
    "/projects/{project_id}/film-consent",
    response_model=FilmConsentRead,
)
def get_film_consent(
    project_id: UUID,
    user: WorkspaceDep,
    session: SessionDep,
) -> FilmConsentRead:
    project = _film_project(session, user.workspace_id, project_id)
    record = _consent_record(session, user.workspace_id, project.id)
    if record is None or not record.granted or not isinstance(record.details_json, dict):
        raise HTTPException(status_code=404, detail={"code": "FILM_CONSENT_NOT_FOUND"})
    _audit(session, user, "film.consent.read", "film_consent", project.id)
    session.commit()
    return _read_consent(project_id, record)


@router.get(
    "/projects/{project_id}/film-scenes",
    response_model=list[FilmSceneRead],
)
def list_film_scenes(
    project_id: UUID,
    user: WorkspaceDep,
    session: SessionDep,
) -> list[FilmSceneRead]:
    project = _film_project(session, user.workspace_id, project_id)
    scenes = session.scalars(
        select(FilmScene)
        .where(
            FilmScene.workspace_id == user.workspace_id,
            FilmScene.project_id == project.id,
        )
        .order_by(FilmScene.story_order, FilmScene.scene_id)
    ).all()
    _audit(session, user, "film.scenes.read", "film_scenes", project.id)
    session.commit()
    return [_read_scene(scene) for scene in scenes]


@router.post(
    "/projects/{project_id}/film-screenplay/parse",
    response_model=FilmScreenplayParseResponse,
)
def parse_film_screenplay(
    project_id: UUID,
    user: FilmSceneManageDep,
    session: SessionDep,
    screenplay: UploadFile = File(...),
) -> FilmScreenplayParseResponse:
    project = _film_project(session, user.workspace_id, project_id)
    consent = _consent_record(session, user.workspace_id, project.id)
    if consent is None or not consent.granted or not isinstance(consent.details_json, dict):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "FILM_CONSENT_REQUIRED",
                "message": "Written processing consent is required before parsing screenplay text.",
            },
        )

    filename = screenplay.filename or ""
    extension = Path(filename).suffix.lower()
    if extension not in {".txt", ".docx", ".pdf"}:
        raise HTTPException(
            status_code=415,
            detail={
                "code": "FILM_SCREENPLAY_FORMAT_UNSUPPORTED",
                "message": "Upload a TXT, DOCX, or PDF screenplay.",
            },
        )
    settings = get_settings()
    data = screenplay.file.read(settings.max_approved_script_bytes + 1)
    if len(data) > settings.max_approved_script_bytes:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "FILM_SCREENPLAY_TOO_LARGE",
                "message": "The screenplay exceeds the configured file-size limit.",
            },
        )
    try:
        text = _extract_document_text(data, extension)
    except (
        PdfReadError,
        OSError,
        UnicodeError,
        ValueError,
        EOFError,
        KeyError,
        zipfile.BadZipFile,
        ElementTree.ParseError,
    ) as error:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "FILM_SCREENPLAY_EXTRACTION_FAILED",
                "message": "Text could not be extracted from this screenplay.",
            },
        ) from error

    scenes = parse_screenplay_scenes(text)
    if not scenes:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "FILM_SCREENPLAY_SCENES_NOT_FOUND",
                "message": "No recognizable INT./EXT. scene headings were found.",
            },
        )
    _audit(
        session,
        user,
        "film.screenplay.parsed",
        "film_screenplay",
        project.id,
        {
            "extension": extension,
            "byte_count": len(data),
            "scene_count": len(scenes),
        },
    )
    session.commit()
    return FilmScreenplayParseResponse(
        extraction_method="deterministic_text_mentions",
        scenes=[
            {
                "scene_id": scene.scene_id,
                "heading": scene.heading,
                "location": scene.location,
                "props": scene.props,
                "costume": scene.costume,
            }
            for scene in scenes
        ],
    )


@router.post(
    "/projects/{project_id}/film-takes",
    response_model=FilmDailyFootageRead,
    status_code=201,
)
async def upload_film_take(
    project_id: UUID,
    user: AssetUploadDep,
    session: SessionDep,
    upload: UploadFile = File(...),
    scene_id: str = Form(..., min_length=1, max_length=120),
    take_number: int = Form(..., ge=1),
    observations_json: str = Form(default="{}"),
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
) -> FilmDailyFootageRead:
    project = _film_project(session, user.workspace_id, project_id)
    if not has_permission(user.role, Permission.FILM_SCENE_MANAGE):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ROLE_PERMISSION_REQUIRED",
                "permission": Permission.FILM_SCENE_MANAGE.value,
            },
        )
    consent = _consent_record(session, user.workspace_id, project.id)
    if consent is None or not consent.granted or not isinstance(consent.details_json, dict):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "FILM_CONSENT_REQUIRED",
                "message": "Written processing consent is required before uploading film takes.",
            },
        )
    scene = session.scalar(
        select(FilmScene).where(
            FilmScene.workspace_id == user.workspace_id,
            FilmScene.project_id == project.id,
            FilmScene.scene_id == scene_id,
        )
    )
    if scene is None:
        raise HTTPException(status_code=404, detail={"code": "FILM_SCENE_NOT_FOUND"})

    filename = (upload.filename or "").replace("\\", "/")
    extension = Path(filename).suffix.lower()
    if extension not in {".mp4", ".mov", ".webm"}:
        await upload.close()
        raise HTTPException(
            status_code=415,
            detail={"code": "FILM_TAKE_FORMAT_UNSUPPORTED", "message": "Upload an MP4, MOV, or WebM take."},
        )
    try:
        observations = FilmTakeObservations.model_validate_json(observations_json)
    except (ValueError, ValidationError) as error:
        await upload.close()
        raise HTTPException(
            status_code=422,
            detail={
                "code": "FILM_TAKE_OBSERVATIONS_INVALID",
                "message": "Take observations must match the supported JSON fields.",
            },
        ) from error

    existing = session.scalar(
        select(Asset).where(
            Asset.workspace_id == user.workspace_id,
            Asset.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        await upload.close()
        existing_take = _film_take_metadata(existing)
        if (
            existing.category != AssetCategory.OTHER_SUPPORTING_MATERIALS.value
            or existing.project_id != project.id
            or existing_take is None
            or existing_take.get("scene_id") != scene_id
            or existing_take.get("take_number") != take_number
        ):
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT"})
        return _film_daily_footage_response(session, user.workspace_id, project.id, scene)
    if any(take.take_number == take_number for take in _load_film_takes(
        session, user.workspace_id, project.id, scene_id
    )):
        await upload.close()
        raise HTTPException(status_code=409, detail={"code": "FILM_TAKE_NUMBER_EXISTS"})

    try:
        storage_key, size_bytes, safe_filename, media_type = await store_upload(
            upload,
            AssetCategory.OTHER_SUPPORTING_MATERIALS,
            user.workspace_id,
            project.id,
        )
    except StorageError as error:
        raise HTTPException(
            status_code=503,
            detail={"code": "STORAGE_BACKEND_UNAVAILABLE"},
        ) from error
    asset = Asset(
        workspace_id=user.workspace_id,
        project_id=project.id,
        idempotency_key=idempotency_key,
        category=AssetCategory.OTHER_SUPPORTING_MATERIALS.value,
        original_filename=safe_filename,
        storage_key=storage_key,
        media_type=media_type,
        size_bytes=size_bytes,
        metadata_json={
            "film_take": {
                "scene_id": scene_id,
                "take_number": take_number,
                "observations": observations.model_dump(mode="json"),
            }
        },
    )
    session.add(asset)
    session.add(
        ProjectReference(
            workspace_id=user.workspace_id,
            project_id=project.id,
            asset=asset,
            reference_type="film_take",
        )
    )
    invalidate_project_approval(session, user.workspace_id, project.id)
    _audit(
        session,
        user,
        "film.take.uploaded",
        "film_take",
        f"{project.id}:{scene_id}:{take_number}",
        {"extension": extension, "size_bytes": size_bytes},
    )
    try:
        session.commit()
    except Exception:
        session.rollback()
        delete_storage_file(storage_key)
        raise
    response = _film_daily_footage_response(session, user.workspace_id, project.id, scene)
    session.commit()
    return response


@router.get(
    "/projects/{project_id}/film-scenes/{scene_id}/takes",
    response_model=FilmDailyFootageRead,
)
def list_film_takes(
    project_id: UUID,
    scene_id: str,
    user: WorkspaceDep,
    session: SessionDep,
) -> FilmDailyFootageRead:
    project = _film_project(session, user.workspace_id, project_id)
    consent = _consent_record(session, user.workspace_id, project.id)
    if consent is None or not consent.granted or not isinstance(consent.details_json, dict):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "FILM_CONSENT_REQUIRED",
                "message": "Written processing consent is required before reading take comparisons.",
            },
        )
    scene = session.scalar(
        select(FilmScene).where(
            FilmScene.workspace_id == user.workspace_id,
            FilmScene.project_id == project.id,
            FilmScene.scene_id == scene_id,
        )
    )
    if scene is None:
        raise HTTPException(status_code=404, detail={"code": "FILM_SCENE_NOT_FOUND"})
    response = _film_daily_footage_response(session, user.workspace_id, project.id, scene)
    _audit(session, user, "film.takes.read", "film_scene", f"{project.id}:{scene_id}")
    session.commit()
    return response


@router.post(
    "/projects/{project_id}/film-scenes/{scene_id}/takes/{take_number}/visual-review",
    response_model=FilmDailyFootageRead,
)
def review_film_take_visual_continuity(
    project_id: UUID,
    scene_id: str,
    take_number: int,
    payload: FilmTakeVisualReviewUpdate,
    user: FilmSceneAdjudicateDep,
    session: SessionDep,
) -> FilmDailyFootageRead:
    project = _film_project(session, user.workspace_id, project_id)
    consent = _consent_record(session, user.workspace_id, project.id)
    if consent is None or not consent.granted or not isinstance(consent.details_json, dict):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "FILM_CONSENT_REQUIRED",
                "message": "Written processing consent is required before reviewing film takes.",
            },
        )
    scene = session.scalar(
        select(FilmScene).where(
            FilmScene.workspace_id == user.workspace_id,
            FilmScene.project_id == project.id,
            FilmScene.scene_id == scene_id,
        )
    )
    if scene is None:
        raise HTTPException(status_code=404, detail={"code": "FILM_SCENE_NOT_FOUND"})

    takes = _load_film_takes(session, user.workspace_id, project.id, scene_id)
    current_index = next(
        (index for index, take in enumerate(takes) if take.take_number == take_number),
        None,
    )
    if current_index is None:
        raise HTTPException(status_code=404, detail={"code": "FILM_TAKE_NOT_FOUND"})
    expected_previous_take = (
        takes[current_index - 1].take_number if current_index > 0 else None
    )
    if payload.previous_take_number != expected_previous_take:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "FILM_TAKE_COMPARISON_STALE",
                "message": "Review the current adjacent take pair and try again.",
            },
        )

    current_asset = session.scalar(
        select(Asset).where(
            Asset.id == str(takes[current_index].asset_id),
            Asset.workspace_id == user.workspace_id,
            Asset.project_id == project.id,
            Asset.deleted_at.is_(None),
        )
    )
    if current_asset is None:
        raise HTTPException(status_code=404, detail={"code": "FILM_TAKE_NOT_FOUND"})
    take_metadata = _film_take_metadata(current_asset)
    if take_metadata is None:
        raise HTTPException(status_code=409, detail={"code": "FILM_TAKE_METADATA_INVALID"})

    reviewed_at = utc_now()
    review_data = {
        **payload.model_dump(mode="json"),
        "reviewer_id": user.user_id,
        "reviewer_name": user.display_name,
        "reviewed_at": reviewed_at.isoformat(),
    }
    existing_reviews = take_metadata.get("visual_reviews", [])
    if not isinstance(existing_reviews, list):
        existing_reviews = []
    current_asset.metadata_json = {
        **(current_asset.metadata_json or {}),
        "film_take": {
            **take_metadata,
            "visual_reviews": [
                review
                for review in existing_reviews
                if not isinstance(review, dict)
                or review.get("previous_take_number") != payload.previous_take_number
            ]
            + [review_data],
        },
    }
    invalidate_project_approval(session, user.workspace_id, project.id)
    _audit(
        session,
        user,
        "film.take.visual_reviewed",
        "film_take",
        f"{project.id}:{scene_id}:{take_number}",
        {
            "previous_take_number": payload.previous_take_number,
            "assessment_count": len(payload.assessments),
            "difference_count": sum(
                assessment.decision == "difference"
                for assessment in payload.assessments
            ),
        },
    )
    session.commit()
    return _film_daily_footage_response(
        session,
        user.workspace_id,
        project.id,
        scene,
    )


@router.post("/jobs/{job_id}/film-master-checks/{check_id}/verification")
def verify_film_master_check(
    job_id: UUID,
    check_id: Literal[
        "film_subtitle_audio_sync",
        "film_caption_audio_sync",
        "film_credits_presence",
        "film_cut_continuity",
    ],
    payload: FilmMasterSyncVerificationUpdate,
    user: FilmSceneAdjudicateDep,
    session: SessionDep,
) -> dict:
    job = session.scalar(
        select(ReviewJob).where(
            ReviewJob.id == str(job_id),
            ReviewJob.workspace_id == user.workspace_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail={"code": "JOB_NOT_FOUND"})
    project = get_project(session, user.workspace_id, UUID(job.project_id))
    if project.video_type != VideoType.FEATURE_FILM.value or job.review_mode != "film":
        raise HTTPException(status_code=409, detail={"code": "FILM_REVIEW_REQUIRED"})

    check_results = list(job.check_results_json or [])
    target_checks = [
        check
        for check in check_results
        if isinstance(check, dict) and check.get("check_id") == check_id
    ]
    if not target_checks:
        raise HTTPException(status_code=409, detail={"code": "FILM_MASTER_CHECK_NOT_AVAILABLE"})

    check_labels = {
        "film_subtitle_audio_sync": "subtitle synchronization",
        "film_caption_audio_sync": "closed-caption synchronization",
        "film_credits_presence": "ending-credit presence",
        "film_cut_continuity": "visual cut continuity",
    }
    if payload.verified and check_id == "film_cut_continuity":
        measured_values = target_checks[0].get("measured_values")
        raw_cut_times = (
            measured_values.get("cut_timestamps")
            if isinstance(measured_values, dict)
            and measured_values.get("heuristic_only") is True
            else None
        )
        if not isinstance(raw_cut_times, list) or any(
            not isinstance(timestamp, (int, float))
            or isinstance(timestamp, bool)
            or not math.isfinite(float(timestamp))
            or timestamp < 0
            for timestamp in raw_cut_times
        ):
            raise HTTPException(
                status_code=409,
                detail={"code": "FILM_CUT_TIMESTAMPS_NOT_AVAILABLE"},
            )
        expected_cut_times = sorted(
            {round(float(timestamp), 2) for timestamp in raw_cut_times if timestamp > 0}
        )
        submitted_cut_times = [
            round(assessment.timestamp_seconds, 2)
            for assessment in payload.cut_reviews
        ]
        if (
            len(submitted_cut_times) != len(set(submitted_cut_times))
            or sorted(submitted_cut_times) != expected_cut_times
        ):
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "FILM_CUT_REVIEW_INCOMPLETE",
                    "message": "Review every detected cut exactly once before marking the check complete.",
                },
            )
    elif payload.cut_reviews:
        raise HTTPException(
            status_code=422,
            detail={"code": "FILM_CUT_REVIEWS_NOT_APPLICABLE"},
        )

    reviewed_at = utc_now()
    for check in target_checks:
        measured_values = check.get("measured_values")
        if not isinstance(measured_values, dict):
            measured_values = {}
        existing_review = measured_values.get("manual_verification")
        original_message = (
            existing_review.get("original_message")
            if isinstance(existing_review, dict)
            and isinstance(existing_review.get("original_message"), str)
            else check.get("message", "This check remains incomplete.")
        )
        if payload.verified:
            measured_values["manual_verification"] = {
                "verified": True,
                "reviewer_id": user.user_id,
                "reviewer_name": user.display_name,
                "reviewed_at": reviewed_at.isoformat(),
                "note": payload.note,
                "original_message": original_message,
                "cut_reviews": [
                    assessment.model_dump(mode="json")
                    for assessment in payload.cut_reviews
                ],
            }
            check["status"] = "complete"
            check["message"] = (
                f"Human reviewer {user.display_name} verified "
                f"{check_labels[check_id]}: {payload.note}"
            )
        else:
            measured_values.pop("manual_verification", None)
            check["status"] = "incomplete"
            check["message"] = original_message
        check["measured_values"] = measured_values

    job.check_results_json = check_results
    findings = session.scalars(
        select(Finding).where(
            Finding.workspace_id == user.workspace_id,
            Finding.job_id == job.id,
        )
    ).all()
    job.technical_status = derive_technical_status(
        check_results,
        [{"severity": finding.severity} for finding in findings],
        video_type=project.video_type,
        review_mode=job.review_mode,
    )
    invalidate_project_approval(session, user.workspace_id, project.id)
    _audit(
        session,
        user,
        "film.master_check.verified" if payload.verified else "film.master_check.unverified",
        "review_job",
        job.id,
        {
            "check_id": check_id,
            "verified": payload.verified,
            "cut_review_count": len(payload.cut_reviews),
        },
    )
    session.commit()
    return {
        "job_id": job.id,
        "check_id": check_id,
        "check_results": check_results,
        "technical_status": job.technical_status,
    }


@router.post(
    "/projects/{project_id}/film-scenes/split",
    response_model=FilmSceneSplitResponse,
)
def preview_film_scene_split(
    project_id: UUID,
    payload: FilmSceneSplitRequest,
    user: FilmSceneManageDep,
    session: SessionDep,
) -> FilmSceneSplitResponse:
    project = _film_project(session, user.workspace_id, project_id)
    consent = _consent_record(session, user.workspace_id, project.id)
    if consent is None or not consent.granted or not isinstance(consent.details_json, dict):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "FILM_CONSENT_REQUIRED",
                "message": "Written processing consent is required before splitting film edit data.",
            },
        )
    return _film_scene_split_preview(
        project_id=project_id,
        project=project,
        user=user,
        session=session,
        source_format=payload.source_format,
        source_text=payload.source_text,
        frame_rate=payload.frame_rate,
        timecode_mode=payload.timecode_mode,
    )


@router.post(
    "/projects/{project_id}/film-scenes/split-upload",
    response_model=FilmSceneSplitResponse,
)
def preview_uploaded_film_scene_split(
    project_id: UUID,
    user: FilmSceneManageDep,
    session: SessionDep,
    timeline_file: UploadFile = File(...),
    source_format: Literal["edl", "otio", "timecode_mapping"] = Form(...),
    timecode_mode: Literal["drop_frame", "non_drop_frame"] = Form("non_drop_frame"),
    frame_rate: float | None = Form(None),
) -> FilmSceneSplitResponse:
    project = _film_project(session, user.workspace_id, project_id)
    consent = _consent_record(session, user.workspace_id, project.id)
    if consent is None or not consent.granted or not isinstance(consent.details_json, dict):
        raise HTTPException(
            status_code=409,
            detail={
                "code": "FILM_CONSENT_REQUIRED",
                "message": "Written processing consent is required before importing film edit data.",
            },
        )

    extension = Path(timeline_file.filename or "").suffix.casefold()
    accepted_extensions = (
        {".edl"}
        if source_format == "edl"
        else {".otio", ".json"}
        if source_format == "otio"
        else {".json"}
    )
    if extension not in accepted_extensions:
        raise HTTPException(
            status_code=415,
            detail={
                "code": "FILM_TIMELINE_FORMAT_UNSUPPORTED",
                "message": "Upload an .edl file for EDL or a .otio/.json file for a JSON timeline format.",
            },
        )
    content = timeline_file.file.read(MAX_FILM_TIMELINE_BYTES + 1)
    if len(content) > MAX_FILM_TIMELINE_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "FILM_TIMELINE_TOO_LARGE",
                "message": "The timeline file exceeds the 1 MiB import limit.",
            },
        )
    try:
        source_text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "FILM_TIMELINE_ENCODING_INVALID",
                "message": "Timeline files must contain valid UTF-8 text.",
            },
        ) from error
    return _film_scene_split_preview(
        project_id=project_id,
        project=project,
        user=user,
        session=session,
        source_format=source_format,
        source_text=source_text,
        frame_rate=frame_rate,
        timecode_mode=timecode_mode,
    )


def _film_scene_split_preview(
    *,
    project_id: UUID,
    project: Project,
    user: AuthenticatedUser,
    session: SessionDep,
    source_format: Literal["edl", "otio", "timecode_mapping"],
    source_text: str,
    frame_rate: float | None,
    timecode_mode: Literal["drop_frame", "non_drop_frame"],
) -> FilmSceneSplitResponse:
    try:
        encoded_size = len(source_text.encode("utf-8"))
    except UnicodeEncodeError as error:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "FILM_TIMELINE_ENCODING_INVALID",
                "message": "Timeline text contains invalid Unicode.",
            },
        ) from error
    if encoded_size > MAX_FILM_TIMELINE_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "FILM_TIMELINE_TOO_LARGE",
                "message": "The timeline input exceeds the 1 MiB import limit.",
            },
        )
    if not source_text.strip() or any(
        ord(character) < 32 and character not in "\r\n\t"
        for character in source_text
    ):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "FILM_TIMELINE_TEXT_INVALID",
                "message": "Timeline input is empty or contains unsupported control characters.",
            },
        )
    try:
        segments = split_film_source(
            source_format,
            source_text,
            frame_rate=frame_rate,
            timecode_mode=timecode_mode,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "FILM_EDIT_LIST_INVALID",
                "message": str(error),
            },
        ) from error
    _audit(
        session,
        user,
        "film.scenes.split_previewed",
        "film_scenes",
        project.id,
        {
            "source_format": source_format,
            "segment_count": len(segments),
            "timecode_mode": timecode_mode,
        },
    )
    session.commit()
    return FilmSceneSplitResponse(
        project_id=project_id,
        source_format=source_format,
        story_order_assigned=False,
        message=(
            "Segments preserve edit-list timeline order and source PTS. "
            "Narrative story-event order is not inferred; assign it before saving scenes."
        ),
        segments=segments,
    )


@router.put(
    "/projects/{project_id}/film-scenes/{scene_id}",
    response_model=FilmSceneRead,
)
def upsert_film_scene(
    project_id: UUID,
    scene_id: str,
    payload: FilmSceneUpsert,
    user: FilmSceneManageDep,
    session: SessionDep,
) -> FilmSceneRead:
    if not SCENE_ID_PATTERN.fullmatch(scene_id):
        raise HTTPException(status_code=422, detail={"code": "FILM_SCENE_ID_INVALID"})
    project = _film_project(session, user.workspace_id, project_id)
    data = payload.model_dump(mode="json")
    hash_data = {key: value for key, value in data.items() if key != "decision"}
    content_hash = film_scene_content_hash(hash_data)
    scene = session.scalar(
        select(FilmScene).where(
            FilmScene.workspace_id == user.workspace_id,
            FilmScene.project_id == project.id,
            FilmScene.scene_id == scene_id,
        )
    )
    if scene is None:
        scene = FilmScene(
            workspace_id=user.workspace_id,
            project_id=project.id,
            scene_id=scene_id,
            story_order=payload.story_order,
            content_hash=content_hash,
            data_json=data,
        )
        session.add(scene)
    else:
        if scene.content_hash != content_hash:
            scene.story_pass_hash = None
            scene.shot_pass_hash = None
        scene.story_order = payload.story_order
        scene.content_hash = content_hash
        scene.data_json = data
    _audit(
        session,
        user,
        "film.scene.updated",
        "film_scene",
        f"{project.id}:{scene_id}",
        {"content_hash": content_hash},
    )
    session.commit()
    session.refresh(scene)
    return _read_scene(scene)


@router.patch(
    "/projects/{project_id}/film-scenes/{scene_id}/decision",
    response_model=FilmSceneRead,
)
def adjudicate_film_scene(
    project_id: UUID,
    scene_id: str,
    payload: FilmSceneDecisionUpdate,
    user: FilmSceneManageDep,
    session: SessionDep,
) -> FilmSceneRead:
    project = _film_project(session, user.workspace_id, project_id)
    scene = session.scalar(
        select(FilmScene).where(
            FilmScene.workspace_id == user.workspace_id,
            FilmScene.project_id == project.id,
            FilmScene.scene_id == scene_id,
        )
    )
    if scene is None:
        raise HTTPException(status_code=404, detail={"code": "FILM_SCENE_NOT_FOUND"})
    if payload.decision.value == "keep" and not has_permission(
        user.role,
        Permission.FILM_SCENE_ADJUDICATE,
    ):
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ROLE_PERMISSION_REQUIRED",
                "permission": Permission.FILM_SCENE_ADJUDICATE.value,
            },
        )
    data = dict(scene.data_json)
    data["decision"] = payload.decision.value
    scene.data_json = data
    scene.intentional_reason = payload.reason if payload.decision.value == "keep" else None
    _audit(
        session,
        user,
        "film.scene.adjudicated",
        "film_scene",
        f"{project.id}:{scene_id}",
        {"decision": payload.decision.value, "reason": payload.reason},
    )
    session.commit()
    session.refresh(scene)
    return _read_scene(scene)


@router.get(
    "/projects/{project_id}/film-ledger",
    response_model=list[FilmContinuityConflict],
)
def read_film_continuity_ledger(
    project_id: UUID,
    user: WorkspaceDep,
    session: SessionDep,
) -> list[FilmContinuityConflict]:
    project = _film_project(session, user.workspace_id, project_id)
    scenes = session.scalars(
        select(FilmScene)
        .where(
            FilmScene.workspace_id == user.workspace_id,
            FilmScene.project_id == project.id,
        )
        .order_by(FilmScene.story_order, FilmScene.scene_id)
    ).all()
    frames_by_id = {scene.scene_id: scene.data_json.get("evidence_frames", []) for scene in scenes}
    conflicts = film_continuity_conflicts(scenes)
    _audit(session, user, "film.continuity.read", "film_ledger", project.id)
    session.commit()
    return [
        FilmContinuityConflict(
            **conflict,
            evidence_frames=[
                *frames_by_id.get(conflict["previous_scene_id"], []),
                *frames_by_id.get(conflict["current_scene_id"], []),
            ],
        )
        for conflict in conflicts
    ]


def _safe_csv_cell(value: object) -> str:
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(("=", "+", "-", "@")) else text


@router.get("/projects/{project_id}/film-export")
def export_film_scenes(
    project_id: UUID,
    user: WorkspaceDep,
    session: SessionDep,
    format: Literal["json", "csv", "markers"] = Query(default="json"),
) -> Response:
    project = _film_project(session, user.workspace_id, project_id)
    scenes = session.scalars(
        select(FilmScene)
        .where(
            FilmScene.workspace_id == user.workspace_id,
            FilmScene.project_id == project.id,
        )
        .order_by(FilmScene.story_order, FilmScene.scene_id)
    ).all()
    records = [_read_scene(scene).model_dump(mode="json") for scene in scenes]
    _audit(session, user, "film.scenes.exported", "film_scenes", project.id, {"format": format})
    session.commit()
    if format == "markers":
        markers = []
        unmapped_scene_ids = []
        for record in records:
            if (
                not record["source_timecode_start"]
                or not record["source_timecode_end"]
                or record["frame_rate"] is None
            ):
                unmapped_scene_ids.append(record["scene_id"])
                continue
            markers.append(
                {
                    "scene_id": record["scene_id"],
                    "story_order": record["story_order"],
                    "name": f"Scene {record['story_order'] + 1}: {record['scene_id']}",
                    "source_timecode_start": record["source_timecode_start"],
                    "source_timecode_end": record["source_timecode_end"],
                    "source_pts_start_seconds": record["source_pts_start_seconds"],
                    "source_pts_end_seconds": record["source_pts_end_seconds"],
                    "frame_rate": record["frame_rate"],
                    "timecode_mode": record["timecode_mode"],
                    "note": record["summary"] or None,
                }
            )
        return JSONResponse(
            content={
                "project_id": str(project.id),
                "markers": markers,
                "unmapped_scene_ids": unmapped_scene_ids,
                "message": (
                    "Markers are included only when source timecodes and frame rate are recorded. "
                    "Scenes without that mapping are listed as unmapped."
                ),
            },
            headers={
                "Content-Disposition": f'attachment; filename="{project.id}-film-markers.json"'
            },
        )
    if format == "json":
        return JSONResponse(
            content={"project_id": str(project.id), "scenes": records},
            headers={"Content-Disposition": f'attachment; filename="{project.id}-scenes.json"'},
        )
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output,
        fieldnames=[
            "scene_id",
            "story_order",
            "story_time",
            "screen_time_start_seconds",
            "screen_time_end_seconds",
            "source_pts_start_seconds",
            "source_pts_end_seconds",
            "source_timecode_start",
            "source_timecode_end",
            "frame_rate",
            "source_take",
            "shot_ids",
            "characters",
            "costume",
            "props",
            "injuries",
            "location",
            "time_of_day",
            "weather",
            "screen_direction",
            "action_state",
            "narrative_knowledge",
            "reference_ids",
            "evidence_frames",
            "approved_exceptions",
            "continuity_start",
            "continuity_end",
            "summary",
            "timecode_mode",
            "decision",
            "content_hash",
            "intentional_reason",
            "updated_at",
        ],
    )
    writer.writeheader()
    for record in records:
        writer.writerow(
            {
                key: _safe_csv_cell(
                    json.dumps(record.get(key), ensure_ascii=False)
                    if isinstance(record.get(key), (dict, list))
                    else record.get(key)
                )
                for key in writer.fieldnames or []
            }
        )
    return Response(
        content=output.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{project.id}-scenes.csv"'},
    )
