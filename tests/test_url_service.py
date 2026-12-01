import socket
import pytest

from app.core.security import URLSecurityError
from app.services.url_service import (
    InvalidMediaURLError,
    Platform,
    UnsupportedPlatformError,
    detect_platform,
    inspect_media_url,
)


def _public_dns_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


@pytest.mark.parametrize(
    ("url", "expected_platform"),
    [
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", Platform.YOUTUBE),
        ("https://youtu.be/dQw4w9WgXcQ", Platform.YOUTUBE),
        ("https://www.youtube.com/shorts/abc123", Platform.YOUTUBE),
        ("https://www.instagram.com/reel/C12345/", Platform.INSTAGRAM),
        ("https://www.facebook.com/watch/?v=12345", Platform.FACEBOOK),
        ("https://fb.watch/abc123/", Platform.FACEBOOK),
        ("https://x.com/user/status/1234567890", Platform.X),
        ("https://twitter.com/user/status/1234567890", Platform.X),
        ("https://www.tiktok.com/@creator/video/123456", Platform.TIKTOK),
        ("https://vm.tiktok.com/ZM12345/", Platform.TIKTOK),
        ("https://in.pinterest.com/pin/123456789/", Platform.PINTEREST),
        ("https://pin.it/abc123", Platform.PINTEREST),
    ],
)
def test_inspect_media_url_detects_supported_platforms(url: str, expected_platform: Platform):
    result = inspect_media_url(url, resolver=_public_dns_resolver)
    assert result.platform == expected_platform
    assert result.resolved_ips == ("93.184.216.34",)


@pytest.mark.parametrize(
    "host",
    [
        "evil-youtube.com",
        "youtube.com.evil.com",
        "vimeo.com",
        "a.b.pinterest.com",
        "t.co",
    ],
)
def test_detect_platform_blocks_lookalike_and_unsupported_domains(host: str):
    with pytest.raises(UnsupportedPlatformError):
        detect_platform(host)


@pytest.mark.parametrize(
    "bad_target",
    [
        "https://www.youtube.com/",
        "https://www.youtube.com",
        "https://www.youtube.com/watch",
        "https://www.youtube.com/watch?v=",
        "https://x.com/",
        "https://pin.it",
    ],
)
def test_inspect_media_url_rejects_homepages_and_missing_video_id(bad_target: str):
    with pytest.raises(InvalidMediaURLError):
        inspect_media_url(bad_target, check_dns=False)


def test_inspect_media_url_blocks_ssrf_before_platform_check():
    with pytest.raises(URLSecurityError):
        inspect_media_url("https://www.youtube.com@127.0.0.1/watch?v=123", check_dns=False)