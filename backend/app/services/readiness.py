from pydantic import ValidationError

from app.db.models import ConsentRecord
from app.schemas.reviews import LabelRightsChecklistData

REQUIRED_TECHNICAL_CHECKS = {
    "metadata",
    "black_frames",
    "frozen_frames",
    "exposure_clipping",
    "repeated_frames_cadence",
    "flicker",
    "silence",
    "loudness",
    "audio_sample_clipping",
}
REQUIRED_APPROVAL_CHECKS = {
    "visual_review",
    "creative_effectiveness",
}
REQUIRED_AI_REVIEW_CHECKS = {
    "visual_country_details",
    "order_of_events",
    "speech_lip_sync",
    "speech_transcription",
    "attention_risk",
}
NON_ACTIONABLE_DECISIONS = ("rejected", "intentional", "dismissed")
LABEL_RIGHTS_CONSENT_TYPE = "label_rights_checklist"


def delivery_qc_state_for_technical_status(technical_status: str) -> str:
    if technical_status == "pass":
        return "pass"
    if technical_status == "fail":
        return "fail"
    return "incomplete"


def review_mode_status(review_mode: str, technical_status: str) -> str | None:
    if review_mode == "quick_scan":
        return "Triage only (not a release certificate)"
    if review_mode == "delivery_qc":
        state = delivery_qc_state_for_technical_status(technical_status)
        return {
            "pass": "Delivery checks passed",
            "fail": "Delivery checks failed",
            "incomplete": "Delivery checks incomplete",
        }[state]
    if review_mode == "film":
        final_master_status = (
            "pass"
            if technical_status == "pass"
            else "hold"
            if technical_status in {"conditional", "fail"}
            else "incomplete"
        )
        return f"Final master: {final_master_status}"
    return None


def all_required_checks_complete(
    check_results: list[dict] | None,
    *,
    video_type: str | None = None,
    review_mode: str = "standard",
) -> bool:
    if review_mode != "standard":
        return False

    statuses = {
        result.get("check_id"): result.get("status")
        for result in check_results or []
        if isinstance(result, dict)
    }
    if not all(statuses.get(check_id) == "complete" for check_id in REQUIRED_TECHNICAL_CHECKS):
        return False
    if video_type == "meta_ad" and statuses.get("visual_safe_zone") != "complete":
        return False
    if statuses.get("visual_review") != "complete":
        return False
    if not all(statuses.get(check_id) == "complete" for check_id in REQUIRED_AI_REVIEW_CHECKS):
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
        and not language_verification_pending(check_results)
        and not not_verified_checks(check_results)
    )


def incomplete_approval_checks(
    check_results: list[dict] | None,
    *,
    video_type: str | None,
    review_mode: str,
) -> list[str]:
    required_checks = (
        REQUIRED_TECHNICAL_CHECKS
        | REQUIRED_AI_REVIEW_CHECKS
        | REQUIRED_APPROVAL_CHECKS
    )
    if video_type == "meta_ad":
        required_checks = required_checks | {"visual_safe_zone"}
    statuses = {
        result.get("check_id"): result.get("status")
        for result in check_results or []
        if isinstance(result, dict)
    }
    incomplete = {
        check_id
        for check_id in required_checks
        if statuses.get(check_id) != "complete"
    }
    if not all_required_checks_complete(
        check_results,
        video_type=video_type,
        review_mode=review_mode,
    ):
        creative_check = next(
            (
                result
                for result in check_results or []
                if isinstance(result, dict)
                and result.get("check_id") == "creative_effectiveness"
            ),
            None,
        )
        measured_values = (
            creative_check.get("measured_values")
            if isinstance(creative_check, dict)
            else None
        )
        coverage = (
            measured_values.get("coverage")
            if isinstance(measured_values, dict)
            else None
        )
        if (
            not isinstance(coverage, dict)
            or coverage.get("percent") != 100
            or not isinstance(coverage.get("scored_weight"), (int, float))
            or isinstance(coverage.get("scored_weight"), bool)
            or coverage.get("scored_weight", 0) <= 0
            or not isinstance(measured_values, dict)
            or not isinstance(measured_values.get("score"), (int, float))
            or isinstance(measured_values.get("score"), bool)
            or measured_values.get("stop_hold_flags")
        ):
            incomplete.add("creative_effectiveness")
    if review_mode != "standard":
        incomplete.add("review_mode")
    incomplete.update(not_verified_checks(check_results))
    if language_verification_pending(check_results):
        incomplete.add("language_verification")
    return sorted(incomplete)


def language_verification_pending(check_results: list[dict] | None) -> bool:
    return any(
        isinstance(result, dict)
        and isinstance(result.get("measured_values"), dict)
        and result["measured_values"].get("human_verification_required") is True
        and result["measured_values"].get("verification_status") != "verified"
        for result in check_results or []
    )


def not_verified_checks(check_results: list[dict] | None) -> list[str]:
    return [
        str(result.get("check_id"))
        for result in check_results or []
        if isinstance(result, dict)
        and (
            str(result.get("check_id", "")).startswith("visual_")
            or result.get("check_id") in REQUIRED_AI_REVIEW_CHECKS
        )
        and isinstance(result.get("measured_values"), dict)
        and result["measured_values"].get("verification_status") == "not_verified"
    ]


def label_rights_complete(record: ConsentRecord | None) -> bool:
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


def label_rights_has_failure(record: ConsentRecord | None) -> bool:
    if record is None or not isinstance(record.details_json, dict):
        return False
    try:
        checklist = LabelRightsChecklistData.model_validate(record.details_json)
    except ValidationError:
        return False
    return any(value == "failed" for value in checklist.model_dump(mode="json").values())
