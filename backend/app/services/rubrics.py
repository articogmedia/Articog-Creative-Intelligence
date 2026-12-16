from functools import lru_cache
import json
from pathlib import Path
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.schemas.reviews import VideoType


RubricId = str
_RUBRIC_DIRECTORY = Path(__file__).resolve().parents[1] / "rubrics"
_RUBRIC_FILENAME = re.compile(r"^([a-z][a-z0-9_]*)\.v([1-9][0-9]*)\.json$")
SUPPORTED_RUBRIC_IDS = {
    video_type.value
    for video_type in VideoType
    if video_type != VideoType.FEATURE_FILM
}
_EXPECTED_RUBRIC_IDS = SUPPORTED_RUBRIC_IDS


class RubricConfigurationError(RuntimeError):
    pass


class RubricCriterionDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=160)
    question: str = Field(min_length=1, max_length=1000)
    weight: int = Field(ge=0, le=100)
    creative_director_marks: bool = False


class RubricStopHoldRule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=64, pattern=r"^[a-z][a-z0-9_]*$")
    label: str = Field(min_length=1, max_length=1000)


class RubricProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    rubric_id: RubricId = Field(pattern=r"^[a-z][a-z0-9_]*$")
    version: int = Field(ge=1)
    criteria: list[RubricCriterionDefinition] = Field(min_length=1)
    stop_hold_rules: list[RubricStopHoldRule]
    objective_weights: dict[str, dict[str, int]] = Field(default_factory=dict)
    evidence_requirements: list[str] = Field(default_factory=list)
    profile_guidance: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_rubric(self) -> "RubricProfile":
        criterion_ids = [criterion.id for criterion in self.criteria]
        if len(criterion_ids) != len(set(criterion_ids)):
            raise ValueError("Criterion IDs must be unique.")
        if sum(criterion.weight for criterion in self.criteria) != 100:
            raise ValueError("Criterion weights must sum to 100.")

        stop_hold_ids = [rule.id for rule in self.stop_hold_rules]
        if len(stop_hold_ids) != len(set(stop_hold_ids)):
            raise ValueError("Stop/hold rule IDs must be unique.")

        expected_criterion_ids = set(criterion_ids)
        for objective, weights in self.objective_weights.items():
            if set(weights) != expected_criterion_ids:
                raise ValueError(
                    f"Objective weight profile {objective!r} must include every criterion exactly once."
                )
            if any(not 0 <= weight <= 100 for weight in weights.values()):
                raise ValueError(f"Objective weight profile {objective!r} contains an invalid weight.")
            if sum(weights.values()) != 100:
                raise ValueError(f"Objective weight profile {objective!r} weights must sum to 100.")
        return self


def load_rubric_file(path: Path) -> RubricProfile:
    try:
        contents = path.read_text(encoding="utf-8")
        rubric = RubricProfile.model_validate_json(contents)
    except (OSError, UnicodeError, json.JSONDecodeError, ValidationError) as error:
        raise RubricConfigurationError(f"Invalid rubric file {path.name}: {error}") from error

    expected_name = f"{rubric.rubric_id}.v{rubric.version}.json"
    if path.name != expected_name:
        raise RubricConfigurationError(
            f"Invalid rubric file {path.name}: expected filename {expected_name!r}."
        )
    return rubric


@lru_cache(maxsize=1)
def _load_rubric_profiles() -> tuple[RubricProfile, ...]:
    if not _RUBRIC_DIRECTORY.is_dir():
        raise RubricConfigurationError(
            f"Rubric directory {_RUBRIC_DIRECTORY} does not exist."
        )

    paths = sorted(_RUBRIC_DIRECTORY.glob("*.json"))
    if not paths:
        raise RubricConfigurationError("No versioned rubric JSON files were found.")

    profiles: list[RubricProfile] = []
    seen_versions: set[tuple[str, int]] = set()
    for path in paths:
        filename_match = _RUBRIC_FILENAME.fullmatch(path.name)
        if filename_match is None:
            raise RubricConfigurationError(
                f"Invalid rubric filename {path.name!r}; use <rubric_id>.v<version>.json."
            )
        rubric = load_rubric_file(path)
        if rubric.rubric_id not in _EXPECTED_RUBRIC_IDS:
            raise RubricConfigurationError(
                f"Unsupported rubric ID {rubric.rubric_id!r} in {path.name!r}."
            )
        key = (rubric.rubric_id, rubric.version)
        if key in seen_versions:
            raise RubricConfigurationError(
                f"Duplicate rubric version {rubric.rubric_id} v{rubric.version}."
            )
        seen_versions.add(key)
        profiles.append(rubric)

    available_ids = {profile.rubric_id for profile in profiles}
    if available_ids != _EXPECTED_RUBRIC_IDS:
        missing = sorted(_EXPECTED_RUBRIC_IDS - available_ids)
        unsupported = sorted(available_ids - _EXPECTED_RUBRIC_IDS)
        raise RubricConfigurationError(
            f"Rubric files must define every supported video type; missing={missing}, unsupported={unsupported}."
        )

    return tuple(sorted(profiles, key=lambda profile: (profile.rubric_id, profile.version)))


def list_rubric_profiles() -> list[RubricProfile]:
    return list(_load_rubric_profiles())


def get_rubric_profile(rubric_id: str, version: int | None = None) -> RubricProfile:
    profiles = [
        profile
        for profile in _load_rubric_profiles()
        if profile.rubric_id == rubric_id
        and (version is None or profile.version == version)
    ]
    if not profiles:
        if version is None:
            raise RubricConfigurationError(f"No rubric is configured for {rubric_id!r}.")
        raise RubricConfigurationError(
            f"Rubric {rubric_id!r} version {version} is not available."
        )
    return max(profiles, key=lambda profile: profile.version)


def save_new_rubric_version(rubric: RubricProfile) -> RubricProfile:
    validated = RubricProfile.model_validate(rubric.model_dump(mode="json"))
    current_versions = [
        profile.version
        for profile in list_rubric_profiles()
        if profile.rubric_id == validated.rubric_id
    ]
    next_profile = validated.model_copy(
        update={"version": max(current_versions, default=0) + 1}
    )
    path = _RUBRIC_DIRECTORY / f"{next_profile.rubric_id}.v{next_profile.version}.json"
    try:
        with path.open("x", encoding="utf-8") as output:
            output.write(next_profile.model_dump_json(indent=2))
            output.write("\n")
    except FileExistsError as error:
        raise RubricConfigurationError(
            f"Rubric version {next_profile.rubric_id} v{next_profile.version} already exists."
        ) from error
    except OSError as error:
        path.unlink(missing_ok=True)
        raise RubricConfigurationError("The new rubric version could not be saved.") from error

    _load_rubric_profiles.cache_clear()
    try:
        return load_rubric_file(path)
    except RubricConfigurationError:
        path.unlink(missing_ok=True)
        _load_rubric_profiles.cache_clear()
        raise


def remove_rubric_version(rubric_id: str, version: int) -> None:
    path = _RUBRIC_DIRECTORY / f"{rubric_id}.v{version}.json"
    path.unlink(missing_ok=True)
    _load_rubric_profiles.cache_clear()


def objective_profile_key(objective: str) -> str:
    normalized = objective.strip().casefold()
    return {
        "lead generation": "leads",
        "lead": "leads",
        "leads": "leads",
        "traffic": "leads",
        "sales or conversions": "sales",
        "sales": "sales",
        "awareness": "awareness",
        "brand awareness": "awareness",
        "retargeting": "retargeting",
        "app installs": "app_install",
        "app install": "app_install",
        "app_install": "app_install",
    }.get(normalized, normalized)


def criteria_for_objective(
    rubric: RubricProfile,
    objective: str,
) -> tuple[RubricCriterionDefinition, ...]:
    weights = rubric.objective_weights.get(objective_profile_key(objective))
    if weights is None:
        return tuple(rubric.criteria)
    return tuple(
        criterion.model_copy(update={"weight": weights[criterion.id]})
        for criterion in rubric.criteria
    )
