from dataclasses import dataclass
import socket
from typing import Any, Callable
from urllib.parse import urlencode

import httpx

from app.core.http_client import SafeHTTPClientError, safe_get_json
from app.core.security import URLSecurityError, validate_url_structure
from app.services.url_service import Platform, inspect_media_url

OEMBED_ENDPOINTS: dict[Platform, str] = {
    Platform.YOUTUBE: "https://www.youtube.com/oembed",
    Platform.TIKTOK: "https://www.tiktok.com/oembed",
    Platform.X: "https://publish.twitter.com/oembed",
    Platform.PINTEREST: "https://www.pinterest.com/oembed.json",
}


@dataclass(frozen=True)
class PublicMediaMetadata:
    """Sanitized public metadata retrieved from official platform endpoints."""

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
    note: str | None = None


def _clean_text(value: object, max_length: int) -> str | None:
    """Normalize whitespace and cap length on untrusted text fields."""
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.split())
    if not cleaned:
        return None
    return cleaned[:max_length]


def _parse_positive_int(value: object) -> int | None:
    """Safely parse positive integer dimensions from JSON."""
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if value > 0 else None


def _sanitize_external_url(value: object) -> str | None:
    """Validate URLs returned inside upstream metadata before passing to clients."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        validated = validate_url_structure(value)
    except URLSecurityError:
        return None
    return validated.normalized_url


def _build_oembed_url(platform: Platform, media_url: str) -> str:
    """Construct the official oEmbed query URL for a supported platform."""
    base = OEMBED_ENDPOINTS[platform]
    params: dict[str, str] = {"url": media_url}
    if platform == Platform.YOUTUBE:
        params["format"] = "json"
    elif platform == Platform.X:
        params["omit_script"] = "true"
    return f"{base}?{urlencode(params)}"


def fetch_public_metadata(
    url: str,
    *,
    timeout_seconds: float = 10.0,
    max_url_length: int = 2048,
    resolver: Callable[..., list] = socket.getaddrinfo,
    transport: httpx.BaseTransport | None = None,
) -> PublicMediaMetadata:
    """Validate a media URL and fetch sanitized official public metadata when available."""
    inspected = inspect_media_url(
        url,
        max_length=max_url_length,
        check_dns=True,
        resolver=resolver,
    )

    if inspected.platform not in OEMBED_ENDPOINTS:
        return PublicMediaMetadata(
            platform=inspected.platform,
            normalized_url=inspected.normalized_url,
            metadata_available=False,
            source="none",
            note="Public unauthenticated preview metadata is not exposed by this platform.",
        )

    oembed_url = _build_oembed_url(inspected.platform, inspected.normalized_url)
    try:
        data: dict[str, Any] = safe_get_json(
            oembed_url,
            timeout_seconds=timeout_seconds,
            max_url_length=max(max_url_length * 2, 4096),
            resolver=resolver,
            transport=transport,
        )
    except SafeHTTPClientError:
        return PublicMediaMetadata(
            platform=inspected.platform,
            normalized_url=inspected.normalized_url,
            metadata_available=False,
            source="oembed",
            note="Preview metadata could not be retrieved (the media may be private, unavailable, or rate-limited).",
        )

    # Ignore raw oEmbed HTML to avoid exposing untrusted iframe markup.
    title = _clean_text(data.get("title"), max_length=300)
    author_name = _clean_text(data.get("author_name"), max_length=150)
    author_url = _sanitize_external_url(data.get("author_url"))
    thumbnail_url = _sanitize_external_url(data.get("thumbnail_url"))
    thumbnail_width = _parse_positive_int(data.get("thumbnail_width"))
    thumbnail_height = _parse_positive_int(data.get("thumbnail_height"))

    metadata_available = any((title, author_name, thumbnail_url))

    return PublicMediaMetadata(
        platform=inspected.platform,
        normalized_url=inspected.normalized_url,
        metadata_available=metadata_available,
        source="oembed",
        title=title,
        author_name=author_name,
        author_url=author_url,
        thumbnail_url=thumbnail_url,
        thumbnail_width=thumbnail_width,
        thumbnail_height=thumbnail_height,
        note=(
            None
            if metadata_available
            else "The platform returned no usable public preview metadata."
        ),
    )
