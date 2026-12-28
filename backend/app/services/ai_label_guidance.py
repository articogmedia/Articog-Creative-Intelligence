import re

from app.db.models import Project
from app.schemas.reviews import (
    AIGeneratedContentStatus,
    AIGeneratedComponent,
    AILabelGuidanceItem,
    AILabelGuidanceRuleId,
    AILabelGuidanceStatus,
    LabelRightsChecklistData,
    RightsCheckStatus,
)


_VISUAL_COMPONENTS = {
    AIGeneratedComponent.PERSON,
    AIGeneratedComponent.PLACE,
    AIGeneratedComponent.PRODUCT,
    AIGeneratedComponent.EVENT,
}
_BROAD_TERRITORY_TERMS = ("global", "worldwide", "international", "multiple markets")


def derive_ai_label_guidance(
    project: Project,
    checklist: LabelRightsChecklistData,
) -> list[AILabelGuidanceItem]:
    territory = project.territory.strip()
    components = set(checklist.ai_generated_components)
    has_ai_content = checklist.ai_generated_content == AIGeneratedContentStatus.PRESENT
    content_unknown = checklist.ai_generated_content == AIGeneratedContentStatus.NOT_CHECKED

    india_scope = _country_scope(territory, ("india", "bharat"))
    us_scope = _country_scope(
        territory,
        ("united states", "united states of america", "usa", "u.s.", "us"),
    )
    new_york_scope = _state_scope(territory, "new york", us_scope)
    california_scope = _state_scope(territory, "california", us_scope)

    if checklist.ai_generated_content == AIGeneratedContentStatus.NONE:
        return [
            _item(
                rule_id,
                label,
                AILabelGuidanceStatus.NOT_INDICATED,
                "The checklist says no AI-generated content is present.",
                note,
            )
            for rule_id, label, note in _RULES
        ]

    india_visual_or_audio = bool(components & _VISUAL_COMPONENTS) or AIGeneratedComponent.VOICE in components
    has_ai_person = AIGeneratedComponent.PERSON in components
    has_ai_performer = has_ai_person or AIGeneratedComponent.VOICE in components

    guidance = [
        _india_asci_guidance(
            india_scope,
            territory,
            has_ai_content,
            content_unknown,
            india_visual_or_audio,
            checklist.india_asci_label,
        ),
        _india_it_rules_guidance(
            india_scope,
            territory,
            has_ai_content,
            content_unknown,
            bool(components),
            checklist.india_it_rules_declaration,
        ),
        _new_york_guidance(
            new_york_scope,
            territory,
            has_ai_content,
            content_unknown,
            has_ai_person,
            project.video_type == "meta_ad",
            checklist.new_york_ai_people_disclosure,
        ),
        _california_guidance(
            california_scope,
            territory,
            has_ai_content,
            content_unknown,
            has_ai_performer,
            checklist.california_ai_performer_disclosure,
        ),
        _ftc_guidance(
            us_scope,
            territory,
            has_ai_content,
            content_unknown,
            has_ai_person,
            checklist.us_ftc_ai_testimonial,
        ),
    ]
    return guidance


_RULES: tuple[tuple[AILabelGuidanceRuleId, str, str], ...] = (
    (
        "india_asci",
        "India ASCI",
        "ASCI synthetic content labelling guidelines; effective 29 December 2026.",
    ),
    ("india_it_rules", "India IT Rules", "Reminder: verify declaration requirements for realistic AI media."),
    ("new_york_ai_person", "New York AI person", "Spec describes disclosure for an AI-made person in an ad."),
    (
        "california_ai_performer",
        "California AI performer",
        "Effective 1 Jan 2027 (not in force before that date). From then, California SB 1050 requires a clear and conspicuous disclosure when an ad prominently includes a synthetic performer (AI-generated and not recognisable as a real person; includes voice). Wording should be substantially similar to “This performance features a synthetic performer” or “No human performer is depicted.” Counsel must confirm applicability.",
    ),
    (
        "us_ftc_testimonial",
        "US FTC testimonial",
        'Check for an AI person making a first-person claim such as "I used this".',
    ),
)


def _india_asci_guidance(
    scope: bool | None,
    territory: str,
    has_ai_content: bool,
    content_unknown: bool,
    has_visual_or_audio: bool,
    checklist_status: RightsCheckStatus,
) -> AILabelGuidanceItem:
    rule_id, label, note = _RULES[0]
    if scope is False or (has_ai_content and not has_visual_or_audio):
        return _item(
            rule_id,
            label,
            AILabelGuidanceStatus.NOT_INDICATED,
            "The territory or checked AI components do not indicate this trigger.",
            note,
        )
    if scope is None:
        return _item(rule_id, label, AILabelGuidanceStatus.CHECK_NEEDED, _territory_reason(territory), note)
    if content_unknown:
        return _item(
            rule_id,
            label,
            AILabelGuidanceStatus.CHECK_NEEDED,
            "Confirm whether AI audio or visuals are present; the checklist is not complete.",
            note,
        )
    if checklist_status in {RightsCheckStatus.CONFIRMED, RightsCheckStatus.FAILED}:
        return _item(
            rule_id,
            label,
            AILabelGuidanceStatus.LIKELY_NEEDED,
            "AI audio or visuals are listed and the checklist indicates the label has been addressed or failed. Confirm buyer influence and whether the content could mislead without a label.",
            note,
        )
    return _item(
        rule_id,
        label,
        AILabelGuidanceStatus.CHECK_NEEDED,
        "AI audio or visuals are listed. Check whether they could influence a buyer and mislead without a label; this condition is not established by component type alone.",
        note,
    )


def _india_it_rules_guidance(
    scope: bool | None,
    territory: str,
    has_ai_content: bool,
    content_unknown: bool,
    has_components: bool,
    checklist_status: RightsCheckStatus,
) -> AILabelGuidanceItem:
    rule_id, label, note = _RULES[1]
    if scope is False or (has_ai_content and not has_components):
        return _item(rule_id, label, AILabelGuidanceStatus.NOT_INDICATED, "The territory or checklist does not indicate AI media in scope.", note)
    if scope is None:
        return _item(rule_id, label, AILabelGuidanceStatus.CHECK_NEEDED, _territory_reason(territory), note)
    if content_unknown:
        return _item(rule_id, label, AILabelGuidanceStatus.CHECK_NEEDED, "Confirm whether AI-generated media is present.", note)
    if checklist_status in {RightsCheckStatus.CONFIRMED, RightsCheckStatus.FAILED}:
        return _item(
            rule_id,
            label,
            AILabelGuidanceStatus.LIKELY_NEEDED,
            "The checklist indicates a declaration was addressed or failed; confirm whether the media is realistic and the poster declaration is complete.",
            note,
        )
    return _item(
        rule_id,
        label,
        AILabelGuidanceStatus.CHECK_NEEDED,
        "AI-generated components are listed, but the checklist does not establish whether the media is realistic or declared.",
        note,
    )


def _new_york_guidance(
    scope: bool | None,
    territory: str,
    has_ai_content: bool,
    content_unknown: bool,
    has_ai_person: bool,
    is_ad: bool,
    checklist_status: RightsCheckStatus,
) -> AILabelGuidanceItem:
    rule_id, label, note = _RULES[2]
    if not is_ad or (has_ai_content and not has_ai_person):
        return _item(rule_id, label, AILabelGuidanceStatus.NOT_INDICATED, "No AI-made person in a Meta Ad is indicated by the checklist.", note)
    if scope is False:
        return _item(rule_id, label, AILabelGuidanceStatus.NOT_INDICATED, "The project territory does not include New York.", note)
    if scope is None:
        return _item(rule_id, label, AILabelGuidanceStatus.CHECK_NEEDED, _territory_reason(territory), note)
    if content_unknown:
        return _item(rule_id, label, AILabelGuidanceStatus.CHECK_NEEDED, "Confirm whether an AI-made person appears in the ad.", note)
    if checklist_status == RightsCheckStatus.NOT_APPLICABLE:
        return _item(
            rule_id,
            label,
            AILabelGuidanceStatus.CHECK_NEEDED,
            "The checklist says not applicable, but an AI-made person is listed in a Meta Ad for New York. Reconcile this before release.",
            note,
        )
    return _item(
        rule_id,
        label,
        AILabelGuidanceStatus.LIKELY_NEEDED,
        "An AI-made person is listed in a Meta Ad for New York; confirm that the required disclosure is present.",
        note,
    )


def _california_guidance(
    scope: bool | None,
    territory: str,
    has_ai_content: bool,
    content_unknown: bool,
    has_ai_performer: bool,
    checklist_status: RightsCheckStatus,
) -> AILabelGuidanceItem:
    rule_id, label, note = _RULES[3]
    if has_ai_content and not has_ai_performer:
        return _item(rule_id, label, AILabelGuidanceStatus.NOT_INDICATED, "No AI-made performer is listed in the checklist.", note)
    if scope is False:
        return _item(rule_id, label, AILabelGuidanceStatus.NOT_INDICATED, "The project territory does not include California.", note)
    if scope is None:
        return _item(rule_id, label, AILabelGuidanceStatus.CHECK_NEEDED, _territory_reason(territory), note)
    if content_unknown:
        return _item(rule_id, label, AILabelGuidanceStatus.CHECK_NEEDED, "Confirm whether an AI-made performer appears.", note)
    checklist_note = (
        f" Checklist status: {checklist_status.value.replace('_', ' ')}."
        if checklist_status != RightsCheckStatus.NOT_CHECKED
        else ""
    )
    return _item(
        rule_id,
        label,
        AILabelGuidanceStatus.CHECK_NEEDED,
        "An AI-generated person or voice is listed, but prominence and performer status are not captured. Check needed; SB 1050 takes effect 1 Jan 2027, and counsel must confirm applicability."
        + checklist_note,
        note,
    )


def _ftc_guidance(
    scope: bool | None,
    territory: str,
    has_ai_content: bool,
    content_unknown: bool,
    has_ai_person: bool,
    checklist_status: RightsCheckStatus,
) -> AILabelGuidanceItem:
    rule_id, label, note = _RULES[4]
    if has_ai_content and not has_ai_person:
        return _item(rule_id, label, AILabelGuidanceStatus.NOT_INDICATED, "No AI-made person is listed in the checklist.", note)
    if scope is False:
        return _item(rule_id, label, AILabelGuidanceStatus.NOT_INDICATED, "The project territory is outside the United States.", note)
    if scope is None:
        return _item(rule_id, label, AILabelGuidanceStatus.CHECK_NEEDED, _territory_reason(territory), note)
    if content_unknown:
        return _item(rule_id, label, AILabelGuidanceStatus.CHECK_NEEDED, "Confirm whether an AI-made person appears and speaks.", note)
    if not has_ai_person:
        return _item(rule_id, label, AILabelGuidanceStatus.NOT_INDICATED, "No AI-made person is selected in the checklist.", note)
    if checklist_status == RightsCheckStatus.NOT_APPLICABLE:
        return _item(
            rule_id,
            label,
            AILabelGuidanceStatus.NOT_INDICATED,
            "The checklist marks this disclosure not applicable; recheck if an AI person makes a first-person product-use claim.",
            note,
        )
    if checklist_status in {RightsCheckStatus.CONFIRMED, RightsCheckStatus.FAILED}:
        return _item(
            rule_id,
            label,
            AILabelGuidanceStatus.LIKELY_NEEDED,
            "The checklist indicates the AI testimonial disclosure was addressed or failed; verify any first-person product-use claim and resolve the status.",
            note,
        )
    return _item(
        rule_id,
        label,
        AILabelGuidanceStatus.CHECK_NEEDED,
        'An AI-made person is listed. Check whether they speak a first-person product-use claim such as "I used this".',
        note,
    )


def _country_scope(territory: str, names: tuple[str, ...]) -> bool | None:
    normalized = _normalize(territory)
    if not normalized or any(term in normalized for term in _BROAD_TERRITORY_TERMS):
        return None
    if any(_contains_name(normalized, name) for name in names):
        return True
    if any(_contains_name(normalized, name) for name in ("new york", "california")):
        return False
    return False


def _state_scope(territory: str, state: str, us_scope: bool | None) -> bool | None:
    normalized = _normalize(territory)
    if not normalized or any(term in normalized for term in _BROAD_TERRITORY_TERMS):
        return None
    if _contains_name(normalized, state):
        return True
    if us_scope is True:
        return None
    return False


def _normalize(value: str) -> str:
    return re.sub(r"[^a-z0-9.]+", " ", value.casefold()).strip()


def _contains_name(territory: str, name: str) -> bool:
    normalized_name = _normalize(name)
    if normalized_name in {"us", "u.s.", "usa"}:
        return bool(re.search(r"\b(?:us|u\.s\.|usa)\b", territory)) or "united states" in territory
    return f" {normalized_name} " in f" {territory} "


def _territory_reason(territory: str) -> str:
    if not territory:
        return "Project territory is missing; select the target territory before relying on this guidance."
    return f"Territory “{territory}” is too broad or incomplete to determine whether this rule applies."


def _item(
    rule_id: AILabelGuidanceRuleId,
    label: str,
    status: AILabelGuidanceStatus,
    reason: str,
    note: str | None,
) -> AILabelGuidanceItem:
    return AILabelGuidanceItem(
        rule_id=rule_id,
        label=label,
        status=status,
        reason=reason,
        note=note,
    )
