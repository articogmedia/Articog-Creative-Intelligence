from functools import lru_cache
import json
from typing import Any

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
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
