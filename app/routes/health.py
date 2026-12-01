from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.core.config import Settings, get_settings
from app.services.media_processor import check_ffmpeg_available

router = APIRouter(tags=["Health"])


class HealthResponse(BaseModel):
    """Service readiness payload including external media tool status."""

    status: str
    app: str
    environment: str
    version: str
    media_tools: dict[str, bool]


@router.get("/health", response_model=HealthResponse)
def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Return service health and safe runtime metadata."""
    return HealthResponse(
        status="healthy",
        app=settings.APP_NAME,
        environment=settings.APP_ENV,
        version=settings.APP_VERSION,
        media_tools=check_ffmpeg_available(),
    )