import socket
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.rate_limit import enforce_rate_limit
from app.core.security import URLSecurityError
from app.services.url_service import (
    InvalidMediaURLError,
    Platform,
    inspect_media_url,
)

router = APIRouter(prefix="/media", tags=["Media"])


def get_dns_resolver() -> Callable[..., list]:
    """Return the DNS resolver used for SSRF checks (overridable in tests)."""
    return socket.getaddrinfo


class MediaInspectRequest(BaseModel):
    """Input payload containing a user-submitted media URL."""

    url: str = Field(..., min_length=1, max_length=4096)


class MediaInspectResponse(BaseModel):
    """Validated media URL classification before extraction."""

    platform: Platform
    normalized_url: str
    hostname: str
    authorized_only: bool = True
    supported_outputs: list[str]
    message: str


@router.get("/platforms")
def list_supported_platforms() -> dict[str, list[str]]:
    """Return the list of supported public media platforms."""
    return {"platforms": [platform.value for platform in Platform]}


@router.post(
    "/inspect",
    response_model=MediaInspectResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def inspect_url_endpoint(
    payload: MediaInspectRequest,
    settings: Settings = Depends(get_settings),
    resolver: Callable[..., list] = Depends(get_dns_resolver),
) -> MediaInspectResponse:
    """Validate URL security, allowlist platform, and return normalized target info."""
    try:
        inspected = inspect_media_url(
            payload.url,
            max_length=settings.MAX_URL_LENGTH,
            check_dns=True,
            resolver=resolver,
        )
    except (URLSecurityError, InvalidMediaURLError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    return MediaInspectResponse(
        platform=inspected.platform,
        normalized_url=inspected.normalized_url,
        hostname=inspected.hostname,
        authorized_only=True,
        supported_outputs=["video", "audio_mp3", "thumbnail"],
        message="URL passed security and platform checks for authorized media processing.",
    )