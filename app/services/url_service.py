from dataclasses import dataclass
from enum import StrEnum
import socket
from typing import Callable
from urllib.parse import parse_qs

from app.core.security import (
    ValidatedURL,
    validate_url_structure,
    verify_public_dns,
)


class Platform(StrEnum):
    """Supported public media platforms."""

    YOUTUBE = "youtube"
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    X = "x"
    TIKTOK = "tiktok"
    PINTEREST = "pinterest"


class InvalidMediaURLError(ValueError):
    """Raised when a URL is structurally valid HTTP(S) but not a usable media URL."""


class UnsupportedPlatformError(InvalidMediaURLError):
    """Raised when a URL's domain is outside the supported platform allowlist."""


@dataclass(frozen=True)
class InspectedURL:
    """Validated, platform-classified URL ready for downstream inspection."""

    platform: Platform
    normalized_url: str
    hostname: str
    resolved_ips: tuple[str, ...]


PLATFORM_EXACT_HOSTS: dict[Platform, frozenset[str]] = {
    Platform.YOUTUBE: frozenset({
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
    }),
    Platform.INSTAGRAM: frozenset({
        "instagram.com",
        "www.instagram.com",
        "m.instagram.com",
    }),
    Platform.FACEBOOK: frozenset({
        "facebook.com",
        "www.facebook.com",
        "m.facebook.com",
        "web.facebook.com",
        "fb.watch",
    }),
    Platform.X: frozenset({
        "x.com",
        "www.x.com",
        "mobile.x.com",
        "twitter.com",
        "www.twitter.com",
        "mobile.twitter.com",
    }),
    Platform.TIKTOK: frozenset({
        "tiktok.com",
        "www.tiktok.com",
        "m.tiktok.com",
        "vm.tiktok.com",
        "vt.tiktok.com",
    }),
    Platform.PINTEREST: frozenset({
        "pinterest.com",
        "pin.it",
    }),
}


def detect_platform(hostname: str) -> Platform:
    """Match a normalized hostname against the supported platform allowlist."""
    host = hostname.strip().lower().rstrip(".")

    for platform, hosts in PLATFORM_EXACT_HOSTS.items():
        if host in hosts:
            return platform

    # Pinterest serves regional links on single-level subdomains (e.g., in.pinterest.com)
    if host.endswith(".pinterest.com") and len(host.split(".")) == 3:
        return Platform.PINTEREST

    raise UnsupportedPlatformError(
        "Unsupported domain. Supported platforms: YouTube, Instagram, Facebook, X, TikTok, Pinterest."
    )


def _validate_media_target(validated: ValidatedURL, platform: Platform) -> None:
    """Reject bare homepages and obviously incomplete media URLs."""
    if validated.path == "/" and not validated.query:
        raise InvalidMediaURLError("Please paste a direct media or post URL, not a homepage.")

    if platform == Platform.YOUTUBE and validated.path.rstrip("/") == "/watch":
        params = parse_qs(validated.query)
        video_ids = params.get("v")
        if not video_ids or not video_ids[0].strip():
            raise InvalidMediaURLError("YouTube watch URL must include a 'v' video ID parameter.")


def inspect_media_url(
    url: str,
    *,
    max_length: int = 2048,
    check_dns: bool = True,
    resolver: Callable[..., list] = socket.getaddrinfo,
) -> InspectedURL:
    """Run SSRF checks, domain allowlisting, media-target checks, and optional DNS verification."""
    validated = validate_url_structure(url, max_length=max_length)
    platform = detect_platform(validated.hostname)
    _validate_media_target(validated, platform)

    resolved_ips: tuple[str, ...] = ()
    if check_dns:
        port = validated.port or (443 if validated.scheme == "https" else 80)
        ips = verify_public_dns(validated.hostname, port=port, resolver=resolver)
        resolved_ips = tuple(ips)

    return InspectedURL(
        platform=platform,
        normalized_url=validated.normalized_url,
        hostname=validated.hostname,
        resolved_ips=resolved_ips,
    )