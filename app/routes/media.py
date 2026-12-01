import socket
from typing import Callable, NoReturn

from fastapi import APIRouter, Depends, HTTPException, status
import httpx
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings
from app.core.rate_limit import enforce_rate_limit
from app.core.security import URLSecurityError
from app.services.metadata_service import PublicMediaMetadata, fetch_public_metadata
from app.services.url_service import (
    InvalidMediaURLError,
    Platform,
    inspect_media_url,
)

router = APIRouter(prefix="/media", tags=["Media"])


def get_dns_resolver() -> Callable[..., list]:
    """Return the DNS resolver used for SSRF checks (overridable in tests)."""
    return socket.getaddrinfo


def get_http_transport() -> httpx.BaseTransport | None:
    """Return an optional HTTP transport override (used by tests to mock upstream APIs)."""
    return None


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


class MediaMetadataResponse(BaseModel):
    """Sanitized public preview metadata for a validated media URL."""

    platform: Platform
    normalized_url: str
    metadata_available: bool
    source: str
    title: str | None = None
    author_name: str | None = None
    author_url: str | None = None
    thumbnail_url: str | None = None
    thumbnail_width: int | None = None
    thumbnail_height: int | None = None
    authorized_only: bool = True
    supported_outputs: list[str]
    note: str | None = None


def _raise_bad_request(exc: Exception) -> NoReturn:
    """Convert validation/security domain exceptions into HTTP 400 responses."""
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=str(exc),
    ) from exc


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
        _raise_bad_request(exc)

    return MediaInspectResponse(
        platform=inspected.platform,
        normalized_url=inspected.normalized_url,
        hostname=inspected.hostname,
        authorized_only=True,
        supported_outputs=["video", "audio_mp3", "thumbnail"],
        message="URL passed security and platform checks for authorized media processing.",
    )


@router.post(
    "/metadata",
    response_model=MediaMetadataResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def fetch_metadata_endpoint(
    payload: MediaInspectRequest,
    settings: Settings = Depends(get_settings),
    resolver: Callable[..., list] = Depends(get_dns_resolver),
    transport: httpx.BaseTransport | None = Depends(get_http_transport),
) -> MediaMetadataResponse:
    """Validate a URL and retrieve sanitized official preview metadata when exposed."""
    try:
        meta: PublicMediaMetadata = fetch_public_metadata(
            payload.url,
            timeout_seconds=settings.REQUEST_TIMEOUT_SECONDS,
            max_url_length=settings.MAX_URL_LENGTH,
            resolver=resolver,
            transport=transport,
        )
    except (URLSecurityError, InvalidMediaURLError) as exc:
        _raise_bad_request(exc)

    return MediaMetadataResponse(
        platform=meta.platform,
        normalized_url=meta.normalized_url,
        metadata_available=meta.metadata_available,
        source=meta.source,
        title=meta.title,
        author_name=meta.author_name,
        author_url=meta.author_url,
        thumbnail_url=meta.thumbnail_url,
        thumbnail_width=meta.thumbnail_width,
        thumbnail_height=meta.thumbnail_height,
        authorized_only=True,
        supported_outputs=["video", "audio_mp3", "thumbnail"],
        note=meta.note,
    )