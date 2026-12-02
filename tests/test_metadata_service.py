
import socket
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.security import URLSecurityError
from app.services.metadata_service import fetch_public_metadata
from app.services.url_service import Platform, UnsupportedPlatformError


def _public_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def test_fetch_youtube_oembed_metadata():
    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "title": "  Sample   Video\nTitle ",
                "author_name": "Demo Channel",
                "author_url": "https://www.youtube.com/@demo",
                "thumbnail_url": "https://i.ytimg.com/vi/abc123/hqdefault.jpg",
                "thumbnail_width": 480,
                "thumbnail_height": 360,
                "html": "<iframe src='https://evil.example'></iframe>",
            },
        )

    result = fetch_public_metadata(
        "https://www.youtube.com/watch?v=abc123",
        resolver=_public_resolver,
        transport=httpx.MockTransport(handler),
    )

    assert len(captured_urls) == 1
    assert captured_urls[0].startswith("https://www.youtube.com/oembed?")
    assert result.platform == Platform.YOUTUBE
    assert result.metadata_available is True
    assert result.source == "oembed"
    assert result.title == "Sample Video Title"
    assert result.author_name == "Demo Channel"
    assert result.author_url == "https://www.youtube.com/@demo"
    assert result.thumbnail_url == "https://i.ytimg.com/vi/abc123/hqdefault.jpg"
    assert result.thumbnail_width == 480
    assert result.thumbnail_height == 360


@pytest.mark.parametrize(
    ("url", "platform", "expected_host", "expected_path", "expected_params"),
    [
        (
            "https://www.youtube.com/watch?v=abc123",
            Platform.YOUTUBE,
            "www.youtube.com",
            "/oembed",
            {"format": ["json"]},
        ),
        (
            "https://www.tiktok.com/@creator/video/123456",
            Platform.TIKTOK,
            "www.tiktok.com",
            "/oembed",
            {},
        ),
        (
            "https://x.com/example/status/123456",
            Platform.X,
            "publish.twitter.com",
            "/oembed",
            {"omit_script": ["true"]},
        ),
        (
            "https://www.pinterest.com/pin/123456789/",
            Platform.PINTEREST,
            "www.pinterest.com",
            "/oembed.json",
            {},
        ),
    ],
)
def test_oembed_endpoint_configuration(
    url: str,
    platform: Platform,
    expected_host: str,
    expected_path: str,
    expected_params: dict[str, list[str]],
):
    captured_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        return httpx.Response(
            200,
            json={"title": "Test Preview"},
        )

    result = fetch_public_metadata(
        url,
        resolver=_public_resolver,
        transport=httpx.MockTransport(handler),
    )

    assert len(captured_urls) == 1

    parsed = urlparse(captured_urls[0])
    query_params = parse_qs(parsed.query)

    assert parsed.scheme == "https"
    assert parsed.hostname == expected_host
    assert parsed.path == expected_path
    assert query_params["url"] == [result.normalized_url]

    for key, expected_value in expected_params.items():
        assert query_params[key] == expected_value

    assert result.platform == platform
    assert result.metadata_available is True
    assert result.source == "oembed"


def test_sanitizes_unsafe_thumbnail_and_author_urls():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "title": "Video",
                "author_url": "javascript:alert(1)",
                "thumbnail_url": "http://127.0.0.1/secret.png",
                "thumbnail_width": -10,
            },
        )
    )

    result = fetch_public_metadata(
        "https://www.tiktok.com/@creator/video/123456",
        resolver=_public_resolver,
        transport=transport,
    )

    assert result.metadata_available is True
    assert result.author_url is None
    assert result.thumbnail_url is None
    assert result.thumbnail_width is None


@pytest.mark.parametrize(
    ("url", "expected_platform"),
    [
        ("https://www.instagram.com/reel/C12345/", Platform.INSTAGRAM),
        ("https://www.facebook.com/watch/?v=12345", Platform.FACEBOOK),
    ],
)
def test_platforms_without_public_oembed_return_graceful_fallback(
    url: str,
    expected_platform: Platform,
):
    result = fetch_public_metadata(url, resolver=_public_resolver)

    assert result.platform == expected_platform
    assert result.metadata_available is False
    assert result.source == "none"
    assert result.note is not None


def test_upstream_http_failure_returns_graceful_unavailable_result():
    transport = httpx.MockTransport(lambda request: httpx.Response(404))

    result = fetch_public_metadata(
        "https://www.youtube.com/watch?v=missing",
        resolver=_public_resolver,
        transport=transport,
    )

    assert result.platform == Platform.YOUTUBE
    assert result.metadata_available is False
    assert result.source == "oembed"
    assert result.note is not None


def test_rejects_ssrf_and_unsupported_domains_before_oembed_call():
    with pytest.raises(URLSecurityError):
        fetch_public_metadata(
            "http://127.0.0.1/watch?v=1",
            resolver=_public_resolver,
        )

    with pytest.raises(UnsupportedPlatformError):
        fetch_public_metadata(
            "https://vimeo.com/12345",
            resolver=_public_resolver,
        )


def test_empty_oembed_response_returns_unavailable_metadata():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={})
    )

    result = fetch_public_metadata(
        "https://www.youtube.com/watch?v=abc123",
        resolver=_public_resolver,
        transport=transport,
    )

    assert result.metadata_available is False
    assert result.source == "oembed"
    assert result.title is None
    assert result.note is not None


def test_oembed_response_without_usable_fields_returns_unavailable_metadata():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "title": 123,
                "author_name": None,
                "author_url": "javascript:alert(1)",
                "thumbnail_url": "http://127.0.0.1/private.jpg",
            },
        )
    )

    result = fetch_public_metadata(
        "https://www.youtube.com/watch?v=abc123",
        resolver=_public_resolver,
        transport=transport,
    )

    assert result.metadata_available is False
    assert result.title is None
    assert result.author_name is None
    assert result.thumbnail_url is None
