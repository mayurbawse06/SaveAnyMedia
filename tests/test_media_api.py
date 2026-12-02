
import socket

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.main import app
from app.routes.media import get_dns_resolver, get_http_transport


def _public_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _private_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))]


def _mock_oembed_transport() -> httpx.MockTransport:
    return httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "title": "Public Test Video",
                "author_name": "Test Channel",
                "author_url": "https://www.youtube.com/@test",
                "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
                "thumbnail_width": 480,
                "thumbnail_height": 360,
            },
        )
    )


@pytest.fixture
def client():
    limiter = InMemoryRateLimiter(max_requests=30, window_seconds=60)
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_dns_resolver] = lambda: _public_resolver
    app.dependency_overrides[get_http_transport] = _mock_oembed_transport
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_root_and_health_endpoints(client: TestClient):
    root_res = client.get("/")
    assert root_res.status_code == 200
    assert root_res.json()["status"] == "running"

    health_res = client.get("/health")
    assert health_res.status_code == 200
    health_data = health_res.json()
    assert health_data["status"] == "healthy"
    assert health_data["app"] == "SaveAnyMedia"
    assert health_data["media_tools"] == {"ffmpeg": True, "ffprobe": True}


def test_list_supported_platforms(client: TestClient):
    res = client.get("/api/v1/media/platforms")
    assert res.status_code == 200
    assert res.json()["platforms"] == [
        "youtube",
        "instagram",
        "facebook",
        "x",
        "tiktok",
        "pinterest",
    ]


def test_list_platform_capabilities(client: TestClient):
    res = client.get("/api/v1/media/platforms/capabilities")

    assert res.status_code == 200
    body = res.json()

    platforms = body["platforms"]
    assert [platform["platform"] for platform in platforms] == [
        "youtube",
        "instagram",
        "facebook",
        "tiktok",
        "x",
        "pinterest",
    ]

    youtube = platforms[0]
    assert youtube["display_name"] == "YouTube"
    assert youtube["metadata_supported"] is True
    assert youtube["authentication_required"] is False

    assert any(
        capability["media_type"] == "thumbnail"
        and capability["access_level"] == "public"
        and capability["available"] is True
        for capability in youtube["capabilities"]
    )

    instagram = next(
        platform for platform in platforms
        if platform["platform"] == "instagram"
    )
    assert instagram["metadata_supported"] is False
    assert all(
        capability["available"] is False
        for capability in instagram["capabilities"]
    )


def test_inspect_valid_youtube_url(client: TestClient):
    res = client.post(
        "/api/v1/media/inspect",
        json={"url": "  HTTPS://www.YouTube.com/watch?v=dQw4w9WgXcQ#t=5  "},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["platform"] == "youtube"
    assert body["normalized_url"] == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    assert body["hostname"] == "www.youtube.com"
    assert body["authorized_only"] is True
    assert body["supported_outputs"] == ["thumbnail"]


def test_inspect_reports_no_available_outputs_for_instagram(client: TestClient):
    res = client.post(
        "/api/v1/media/inspect",
        json={"url": "https://www.instagram.com/reel/C12345/"},
    )
    assert res.status_code == 200
    assert res.json()["supported_outputs"] == []


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1:8000/health",
        "http://169.254.169.254/latest/meta-data/",
        "https://vimeo.com/123456",
        "https://www.youtube.com/",
    ],
)
def test_inspect_rejects_unsafe_or_unsupported_urls(client: TestClient, bad_url: str):
    res = client.post("/api/v1/media/inspect", json={"url": bad_url})
    assert res.status_code == 400
    assert "detail" in res.json()


def test_inspect_blocks_private_dns_resolution(client: TestClient):
    app.dependency_overrides[get_dns_resolver] = lambda: _private_resolver
    res = client.post(
        "/api/v1/media/inspect",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert res.status_code == 400


def test_inspect_enforces_rate_limit(client: TestClient):
    strict_limiter = InMemoryRateLimiter(max_requests=2, window_seconds=60)
    app.dependency_overrides[get_rate_limiter] = lambda: strict_limiter

    payload = {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}
    assert client.post("/api/v1/media/inspect", json=payload).status_code == 200
    assert client.post("/api/v1/media/inspect", json=payload).status_code == 200

    third = client.post("/api/v1/media/inspect", json=payload)
    assert third.status_code == 429
    assert "Retry-After" in third.headers


def test_metadata_returns_youtube_oembed_preview(client: TestClient):
    res = client.post(
        "/api/v1/media/metadata",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["platform"] == "youtube"
    assert body["metadata_available"] is True
    assert body["source"] == "oembed"
    assert body["title"] == "Public Test Video"
    assert body["author_name"] == "Test Channel"
    assert body["thumbnail_url"] == "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
    assert body["supported_outputs"] == ["thumbnail"]


def test_metadata_returns_graceful_fallback_for_instagram(client: TestClient):
    res = client.post(
        "/api/v1/media/metadata",
        json={"url": "https://www.instagram.com/reel/C12345/"},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["platform"] == "instagram"
    assert body["metadata_available"] is False
    assert body["source"] == "none"
    assert body["supported_outputs"] == []


def test_metadata_blocks_ssrf_url(client: TestClient):
    res = client.post(
        "/api/v1/media/metadata",
        json={"url": "http://127.0.0.1:8000/health"},
    )
    assert res.status_code == 400


def test_metadata_enforces_rate_limit(client: TestClient):
    strict_limiter = InMemoryRateLimiter(max_requests=2, window_seconds=60)
    app.dependency_overrides[get_rate_limiter] = lambda: strict_limiter

    payload = {"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"}

    assert client.post("/api/v1/media/metadata", json=payload).status_code == 200
    assert client.post("/api/v1/media/metadata", json=payload).status_code == 200

    third = client.post("/api/v1/media/metadata", json=payload)
    assert third.status_code == 429
    assert "Retry-After" in third.headers
