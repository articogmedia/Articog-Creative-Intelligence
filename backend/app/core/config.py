from functools import lru_cache
import json
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SafeZoneMargins(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    top: int = Field(ge=0, le=100)
    bottom: int = Field(ge=0, le=100)
    side: int = Field(ge=0, lt=50)

    @model_validator(mode="after")
    def validate_vertical_margins(self) -> "SafeZoneMargins":
        if self.top + self.bottom >= 100:
            raise ValueError("Safe-zone top and bottom margins must leave visible video area.")
        return self


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        populate_by_name=True,
        extra="ignore",
    )

    app_name: str = "Articog Creative Intelligence API"
    environment: str = "development"
    database_url: str = "sqlite:///./articog.db"
    redis_url: str = ""
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )
    api_tokens_json: str = Field(default="{}", validation_alias="ARTICOG_API_TOKENS_JSON")
    safe_zone_config_json: str = Field(
        default='{"reels":{"top":14,"bottom":35,"side":6}}',
        validation_alias="ARTICOG_SAFE_ZONE_CONFIG_JSON",
    )
    asset_signing_secret: str = ""
    private_storage_dir: str = "./private_assets"
    max_video_bytes: int = 2 * 1024 * 1024 * 1024
    max_reference_bytes: int = 25 * 1024 * 1024
    max_visual_reference_file_bytes: int = 5 * 1024 * 1024
    max_visual_reference_total_bytes: int = 15 * 1024 * 1024
    max_approved_script_bytes: int = 2 * 1024 * 1024
    ffmpeg_bin: str = "ffmpeg"
    ffprobe_bin: str = "ffprobe"
    media_timeout_seconds: int = 120
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    gemini_timeout_seconds: float = 30.0
    gemini_file_upload_timeout_seconds: float = 1800.0
    gemini_file_processing_timeout_seconds: float = 180.0
    gemini_creative_timeout_seconds: float = 300.0
    gemini_max_retries: int = 0

    @property
    def safe_zone_by_placement(self) -> dict[str, SafeZoneMargins]:
        try:
            parsed: Any = json.loads(self.safe_zone_config_json)
        except json.JSONDecodeError as error:
            raise ValueError("ARTICOG_SAFE_ZONE_CONFIG_JSON must be a JSON object") from error
        if not isinstance(parsed, dict):
            raise ValueError("ARTICOG_SAFE_ZONE_CONFIG_JSON must map placements to margins")
        result: dict[str, SafeZoneMargins] = {
            "reels": SafeZoneMargins(top=14, bottom=35, side=6),
        }
        configured_placements: set[str] = set()
        for placement, margins in parsed.items():
            if not isinstance(placement, str) or not placement.strip():
                raise ValueError("Safe-zone placement names must be non-empty strings")
            key = re.sub(r"[^a-z0-9]+", "_", placement.strip().lower()).strip("_")
            if not key or key in configured_placements:
                raise ValueError("Safe-zone placement names must be unique after normalization")
            configured_placements.add(key)
            result[key] = SafeZoneMargins.model_validate(margins)
        return result

    @property
    def api_tokens(self) -> dict[str, str]:
        try:
            parsed: Any = json.loads(self.api_tokens_json)
        except json.JSONDecodeError as error:
            raise ValueError("ARTICOG_API_TOKENS_JSON must be a JSON object") from error
        if not isinstance(parsed, dict) or not all(
            isinstance(token, str) and token and isinstance(workspace, str) and workspace
            for token, workspace in parsed.items()
        ):
            raise ValueError("ARTICOG_API_TOKENS_JSON must map non-empty tokens to workspace IDs")
        return parsed


@lru_cache
def get_settings() -> Settings:
    return Settings()
