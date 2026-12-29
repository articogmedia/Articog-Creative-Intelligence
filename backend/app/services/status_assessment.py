from collections.abc import Iterable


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
AUDIENCE_RISK_CODE_TOKENS = {
    "claim",
    "claims",
    "disclosure",
    "label",
    "policy",
    "rights",
    "safety",
    "sensitive",
    "sensitivity",
}
SEVERITY_RISK = {
    "can_accept": 1,
    "should_fix": 2,
    "must_fix": 3,
}


def derive_technical_status(
    check_results: Iterable[dict],
    deterministic_findings: Iterable[dict],
    *,
    video_type: str,
    review_mode: str,
) -> str:
    checks = [
        check
        for check in check_results
        if isinstance(check, dict) and isinstance(check.get("check_id"), str)
    ]
    check_by_id = {check["check_id"]: check for check in checks}
    if review_mode == "delivery_qc":
        required_checks = {
            check["check_id"]
            for check in checks
            if check["check_id"].startswith("delivery_")
        }
        if not required_checks:
            return "incomplete"
    else:
        required_checks = set(REQUIRED_TECHNICAL_CHECKS)
        if video_type == "meta_ad":
            required_checks.add("visual_safe_zone")

    findings = list(deterministic_findings)
    if any(
        check.get("measured_values", {}).get("conformant") is False
        for check in checks
        if isinstance(check.get("measured_values"), dict)
    ):
        return "fail"
    if any(finding.get("severity") == "must_fix" for finding in findings):
        return "fail"
    if any(check_by_id.get(check_id, {}).get("status") != "complete" for check_id in required_checks):
        return "incomplete"
    if findings or any(
        _positive_finding_count(check)
        for check in checks
        if check["check_id"] == "visual_safe_zone"
    ):
        return "conditional"
    return "pass"


def _positive_finding_count(check: dict) -> bool:
    measured_values = check.get("measured_values")
    if not isinstance(measured_values, dict):
        return False
    finding_count = measured_values.get("finding_count")
    return isinstance(finding_count, int) and not isinstance(finding_count, bool) and finding_count > 0


def derive_audience_risk(findings: Iterable[dict]) -> str:
    risk_rank = 0
    for finding in findings:
        code = finding.get("code")
        severity = finding.get("severity")
        if not isinstance(code, str) or not isinstance(severity, str):
            continue
        code_tokens = set(code.casefold().replace("-", "_").split("_"))
        if not code_tokens.intersection(AUDIENCE_RISK_CODE_TOKENS):
            continue
        risk_rank = max(risk_rank, SEVERITY_RISK.get(severity, 0))
    return {
        0: "not_assessed",
        1: "low",
        2: "medium",
        3: "high",
    }[risk_rank]
