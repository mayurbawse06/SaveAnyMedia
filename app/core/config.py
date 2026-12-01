from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root: D:\SaveAnyMedia (3 levels up from app/core/config.py)
BASE_DIR = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Centralized application settings loaded from environment variables and .env."""

    APP_NAME: str = "SaveAnyMedia"
    APP_DESCRIPTION: str = "Universal Media Processing Platform"
    APP_VERSION: str = "1.0.0"
    APP_ENV: Literal["development", "staging", "production"] = "development"
    DEBUG: bool = False

    API_V1_PREFIX: str = "/api/v1"
    ALLOWED_ORIGINS: str = "http://127.0.0.1:8000,http://localhost:8000"

    # Security and request limits
    MAX_URL_LENGTH: int = Field(default=2048, ge=100, le=8192)
    REQUEST_TIMEOUT_SECONDS: int = Field(default=10, ge=1, le=60)

    # Rate limiting (sliding window per client IP)
    RATE_LIMIT_REQUESTS: int = Field(default=30, ge=1)
    RATE_LIMIT_WINDOW_SECONDS: int = Field(default=60, ge=1)
    TRUST_PROXY_HEADERS: bool = False
    
    # Media processing & FFmpeg resource limits
    MAX_MEDIA_FILE_SIZE_MB: int = Field(default=100, ge=1, le=2048)
    MAX_MEDIA_DURATION_SECONDS: int = Field(default=1800, ge=10, le=7200)
    FFMPEG_TIMEOUT_SECONDS: int = Field(default=60, ge=5, le=300)
    FFPROBE_TIMEOUT_SECONDS: int = Field(default=15, ge=5, le=60)

    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [
            origin.strip()
            for origin in self.ALLOWED_ORIGINS.split(",")
            if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance so .env is read once per process."""
    return Settings()