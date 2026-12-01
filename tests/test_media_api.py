import socket

from fastapi.testclient import TestClient
import pytest

from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.main import app
from app.routes.media import get_dns_resolver


def _public_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _private_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", port))]


@pytest.fixture
def client():
    limiter = InMemoryRateLimiter(max_requests=30, window_seconds=60)
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_dns_resolver] = lambda: _public_resolver
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_root_and_health_endpoints(client: TestClient):
    root_res = client.get("/")
    assert root_res.status_code == 200
    assert root_res.json()["status"] == "running"

    health_res = client.get("/health")
    assert health_res.status_code == 200
    assert health_res.json()["status"] == "healthy"
    assert health_res.json()["app"] == "SaveAnyMedia"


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