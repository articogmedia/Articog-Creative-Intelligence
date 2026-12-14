from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Query, Response, status
from sqlalchemy import and_, case, func, select
from sqlalchemy.exc import IntegrityError
from pydantic import ValidationError

from app.api.deps import SessionDep, WorkspaceDep
from app.db.models import Asset, ConsentRecord, Finding, Project, ReviewerDecision, ReviewJob
from app.schemas.reviews import (
    LabelRightsChecklistData,
    ProjectContextUpdate,
    ProjectCreateRequest,
    ProjectListItem,
    ProjectRead,
    ProjectSummaryRead,
)
from app.services.projects import get_project

router = APIRouter(prefix="/projects", tags=["projects"])
REQUIRED_TECHNICAL_CHECKS = {
    "metadata",
    "black_frames",
    "frozen_frames",
    "silence",
    "loudness",
}
NON_ACTIONABLE_DECISIONS = ("rejected", "intentional", "dismissed")
LABEL_RIGHTS_CONSENT_TYPE = "label_rights_checklist"


def _all_required_checks_complete(check_results: list[dict] | None) -> bool:
    statuses = {
        result.get("check_id"): result.get("status")
        for result in check_results or []
        if isinstance(result, dict)
    }
    if not all(statuses.get(check_id) == "complete" for check_id in REQUIRED_TECHNICAL_CHECKS):
        return False
    if statuses.get("visual_review") != "complete":
        return False
    creative_check = next(
        (
            result
            for result in check_results or []
            if isinstance(result, dict) and result.get("check_id") == "creative_effectiveness"
        ),
        None,
    )
    if creative_check is None or creative_check.get("status") != "complete":
        return False
    measured_values = creative_check.get("measured_values")
    if not isinstance(measured_values, dict):
        return False
    coverage = measured_values.get("coverage")
    if not isinstance(coverage, dict):
        return False
    coverage_percent = coverage.get("percent")
    scored_weight = coverage.get("scored_weight")
    score = measured_values.get("score")
    return (
        coverage_percent == 100
        and isinstance(scored_weight, (int, float))
        and not isinstance(scored_weight, bool)
        and scored_weight > 0
        and isinstance(score, (int, float))
        and not isinstance(score, bool)
        and not measured_values.get("stop_hold_flags")
        and not _not_verified_checks(check_results)
    )


def _not_verified_checks(check_results: list[dict] | None) -> list[str]:
    return [
        str(result.get("check_id"))
        for result in check_results or []
        if isinstance(result, dict)
        and str(result.get("check_id", "")).startswith("visual_")
        and isinstance(result.get("measured_values"), dict)
        and result["measured_values"].get("verification_status") == "not_verified"
    ]


def _creative_assessment_values(
    check_results: list[dict] | None,
) -> tuple[float | None, bool, bool]:
    check = next(
        (
            result
            for result in check_results or []
            if isinstance(result, dict)
            and result.get("check_id") == "creative_effectiveness"
        ),
        None,
    )
    measured_values = check.get("measured_values") if check else None
    if not isinstance(measured_values, dict):
        return None, False, False
    coverage = measured_values.get("coverage")
    coverage_percent = (
        coverage.get("percent")
        if isinstance(coverage, dict) and isinstance(coverage.get("percent"), (int, float))
        else None
    )
    score = measured_values.get("score")
    score_available = isinstance(score, (int, float)) and not isinstance(score, bool)
    return coverage_percent, bool(measured_values.get("stop_hold_flags")), score_available


def _label_rights_complete(record: ConsentRecord | None) -> bool:
    if record is None or not isinstance(record.details_json, dict):
        return False
    try:
        checklist = LabelRightsChecklistData.model_validate(record.details_json)
    except ValidationError:
        return False
    values = checklist.model_dump(mode="json")
    return (
        values["ai_generated_content"] != "not_checked"
        and all(
            value != "not_checked"
            for value in values.values()
            if isinstance(value, str)
        )
    )


def _label_rights_has_failure(record: ConsentRecord | None) -> bool:
    if record is None or not isinstance(record.details_json, dict):
        return False
    try:
        checklist = LabelRightsChecklistData.model_validate(record.details_json)
    except ValidationError:
        return False
    return any(value == "failed" for value in checklist.model_dump(mode="json").values())


def _latest_check_statuses(check_results: list[dict] | None) -> dict[str, str]:
    return {
        str(result["check_id"]): str(result["status"])
        for result in check_results or []
        if isinstance(result, dict)
        and isinstance(result.get("check_id"), str)
        and result.get("status") in {"complete", "incomplete"}
    }


@router.get("", response_model=list[ProjectListItem])
def list_projects(
    workspace: WorkspaceDep,
    session: SessionDep,
    limit: int = Query(default=50, ge=1, le=100),
) -> list[ProjectListItem]:
    projects = session.scalars(
        select(Project)
        .where(Project.workspace_id == workspace.workspace_id)
        .order_by(Project.created_at.desc())
        .limit(limit)
    ).all()
    result: list[ProjectListItem] = []
    for project in projects:
        latest_job = session.scalar(
            select(ReviewJob)
            .where(
                ReviewJob.workspace_id == workspace.workspace_id,
                ReviewJob.project_id == project.id,
            )
            .order_by(ReviewJob.created_at.desc(), ReviewJob.id.desc())
        )
        reference_count = session.scalar(
            select(func.count(Asset.id)).where(
                Asset.workspace_id == workspace.workspace_id,
                Asset.project_id == project.id,
                Asset.category != "main_video",
            )
        )
        rights_record = session.scalar(
            select(ConsentRecord).where(
                ConsentRecord.workspace_id == workspace.workspace_id,
                ConsentRecord.project_id == project.id,
                ConsentRecord.consent_type == LABEL_RIGHTS_CONSENT_TYPE,
            )
        )
        label_rights_complete = _label_rights_complete(rights_record)
        label_rights_failed = _label_rights_has_failure(rights_record)
        must_fix_count = None
        check_results = latest_job.check_results_json if latest_job is not None else []
        not_verified_checks = _not_verified_checks(check_results)
        coverage, creative_has_stop_hold, creative_score_available = _creative_assessment_values(
            check_results
        )
        check_statuses = _latest_check_statuses(check_results)
        if latest_job is not None:
            finding_has_excluded_decision = (
                select(ReviewerDecision.id)
                .where(
                    ReviewerDecision.workspace_id == workspace.workspace_id,
                    ReviewerDecision.finding_id == Finding.id,
                    ReviewerDecision.decision.in_(NON_ACTIONABLE_DECISIONS),
                )
                .exists()
            )
            must_fix_count = session.scalar(
                select(func.count(Finding.id)).where(
                    Finding.workspace_id == workspace.workspace_id,
                    Finding.job_id == latest_job.id,
                    Finding.severity == "must_fix",
                    ~finding_has_excluded_decision,
                )
            ) or 0
        result.append(
            ProjectListItem(
                id=project.id,
                name=project.name,
                video_type=project.video_type,
                created_at=project.created_at,
                latest_job_id=latest_job.id if latest_job is not None else None,
                latest_job_status=latest_job.status if latest_job is not None else None,
                latest_job_has_must_fix=must_fix_count is not None and must_fix_count > 0,
                latest_job_must_fix_count=must_fix_count,
                latest_job_ready_for_review=(
                    latest_job is not None
                    and latest_job.status == "completed"
                    and must_fix_count == 0
                    and _all_required_checks_complete(check_results)
                    and label_rights_complete
                    and not label_rights_failed
                ),
                latest_job_check_statuses=check_statuses,
                latest_job_creative_coverage=coverage,
                latest_job_creative_score_available=creative_score_available,
                latest_job_creative_has_stop_hold=creative_has_stop_hold,
                latest_job_not_verified_checks=not_verified_checks,
                latest_job_label_rights_complete=label_rights_complete,
                latest_job_label_rights_failed=label_rights_failed,
                reference_count=reference_count or 0,
            )
        )
    return result


@router.get("/summary", response_model=ProjectSummaryRead)
def get_project_summary(workspace: WorkspaceDep, session: SessionDep) -> ProjectSummaryRead:
    ranked_jobs = (
        select(
            ReviewJob.project_id.label("project_id"),
            ReviewJob.id.label("id"),
            ReviewJob.status.label("status"),
            ReviewJob.check_results_json.label("check_results_json"),
            func.row_number()
            .over(
                partition_by=ReviewJob.project_id,
                order_by=(ReviewJob.created_at.desc(), ReviewJob.id.desc()),
            )
            .label("rank"),
        )
        .where(ReviewJob.workspace_id == workspace.workspace_id)
        .subquery()
    )
    latest_jobs = (
        select(
            ranked_jobs.c.project_id,
            ranked_jobs.c.id,
            ranked_jobs.c.status,
            ranked_jobs.c.check_results_json,
        )
        .where(ranked_jobs.c.rank == 1)
        .subquery()
    )
    latest_job_has_must_fix = (
        select(Finding.id)
        .where(
            Finding.workspace_id == workspace.workspace_id,
            Finding.job_id == latest_jobs.c.id,
            Finding.severity == "must_fix",
            ~select(ReviewerDecision.id)
            .where(
                ReviewerDecision.workspace_id == workspace.workspace_id,
                ReviewerDecision.finding_id == Finding.id,
                ReviewerDecision.decision.in_(NON_ACTIONABLE_DECISIONS),
            )
            .exists(),
        )
        .exists()
    )
    latest_job_must_fix_count = (
        select(func.count(Finding.id))
        .where(
            Finding.workspace_id == workspace.workspace_id,
            Finding.job_id == latest_jobs.c.id,
            Finding.severity == "must_fix",
            ~select(ReviewerDecision.id)
            .where(
                ReviewerDecision.workspace_id == workspace.workspace_id,
                ReviewerDecision.finding_id == Finding.id,
                ReviewerDecision.decision.in_(NON_ACTIONABLE_DECISIONS),
            )
            .exists(),
        )
        .correlate(latest_jobs)
        .scalar_subquery()
    )
    row = session.execute(
        select(
            func.count(Project.id).label("total_reviews"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                latest_jobs.c.status == "completed",
                                latest_job_has_must_fix,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("fix_first"),
            func.coalesce(
                func.sum(
                    case((latest_jobs.c.status.in_(("queued", "running")), 1), else_=0)
                ),
                0,
            ).label("in_progress"),
            func.coalesce(
                func.sum(case((latest_jobs.c.status == "failed", 1), else_=0)),
                0,
            ).label("failed"),
            func.coalesce(func.sum(latest_job_must_fix_count), 0).label("must_fix_findings"),
        )
        .select_from(Project)
        .outerjoin(latest_jobs, latest_jobs.c.project_id == Project.id)
        .where(Project.workspace_id == workspace.workspace_id)
    ).one()
    latest_job_rows = session.execute(
        select(
            latest_jobs.c.project_id,
            latest_jobs.c.status,
            latest_jobs.c.check_results_json,
            latest_job_has_must_fix,
        )
    ).all()
    rights_records = session.scalars(
        select(ConsentRecord).where(
            ConsentRecord.workspace_id == workspace.workspace_id,
            ConsentRecord.consent_type == LABEL_RIGHTS_CONSENT_TYPE,
        )
    ).all()
    rights_complete_by_project = {
        record.project_id: _label_rights_complete(record)
        for record in rights_records
    }
    rights_failed_by_project = {
        record.project_id: _label_rights_has_failure(record)
        for record in rights_records
    }
    ready_for_review = sum(
        1
        for project_id, job_status, check_results, has_must_fix in latest_job_rows
        if job_status == "completed"
        and not has_must_fix
        and _all_required_checks_complete(check_results)
        and rights_complete_by_project.get(project_id, False)
        and not rights_failed_by_project.get(project_id, False)
    )
    return ProjectSummaryRead(
        total_reviews=row.total_reviews,
        fix_first=row.fix_first,
        in_progress=row.in_progress,
        failed=row.failed,
        ready_for_review=ready_for_review,
        must_fix_findings=row.must_fix_findings,
    )


@router.post("", response_model=ProjectRead, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreateRequest,
    response: Response,
    workspace: WorkspaceDep,
    session: SessionDep,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=16, max_length=128),
) -> Project:
    existing = session.scalar(
        select(Project).where(
            Project.workspace_id == workspace.workspace_id,
            Project.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        proposed = payload.model_dump(exclude={"video_type"})
        if existing.video_type != payload.video_type.value or any(
            getattr(existing, field) != value for field, value in proposed.items()
        ):
            raise HTTPException(status_code=409, detail={"code": "IDEMPOTENCY_KEY_CONFLICT"})
        response.status_code = status.HTTP_200_OK
        return existing

    project = Project(
        workspace_id=workspace.workspace_id,
        idempotency_key=idempotency_key,
        **payload.model_dump(exclude={"video_type"}),
        video_type=payload.video_type.value,
    )
    session.add(project)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = session.scalar(
            select(Project).where(
                Project.workspace_id == workspace.workspace_id,
                Project.idempotency_key == idempotency_key,
            )
        )
        if existing is None:
            raise HTTPException(status_code=409, detail={"code": "PROJECT_CONFLICT"})
        response.status_code = status.HTTP_200_OK
        return existing
    session.refresh(project)
    return project


@router.get("/{project_id}", response_model=ProjectRead)
def read_project(project_id: UUID, workspace: WorkspaceDep, session: SessionDep) -> Project:
    return get_project(session, workspace.workspace_id, project_id)


@router.patch("/{project_id}/context", response_model=ProjectRead)
def update_context(
    project_id: UUID,
    payload: ProjectContextUpdate,
    workspace: WorkspaceDep,
    session: SessionDep,
) -> Project:
    project = get_project(session, workspace.workspace_id, project_id)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(project, field, value)
    session.commit()
    session.refresh(project)
    return project
