from pathlib import Path
import socket
import subprocess

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.main import app
from app.routes.media import get_dns_resolver, get_http_transport


def _public_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _private_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]


def _make_synthetic_mp4(tmp_path: Path, width: int, height: int, name: str) -> bytes:
    out = tmp_path / name
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=duration=1:size={width}x{height}:rate=15",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=1",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            str(out),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    return out.read_bytes()


@pytest.fixture
def client():
    limiter = InMemoryRateLimiter(max_requests=30, window_seconds=60)
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_dns_resolver] = lambda: _public_resolver
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_direct_inspect_requires_authorization_confirmation(client: TestClient):
    res = client.post(
        "/api/v1/media/direct/inspect",
        json={"url": "https://cdn.example.com/demo.mp4", "authorized": False},
    )
    assert res.status_code == 400
    assert "authorized" in res.json()["detail"].lower()


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://127.0.0.1/demo.mp4",
        "http://169.254.169.254/latest/meta-data/",
        "https://cdn.example.com/page.html",
    ],
)
def test_direct_inspect_rejects_ssrf_and_non_media_extensions(client: TestClient, bad_url: str):
    res = client.post(
        "/api/v1/media/direct/inspect",
        json={"url": bad_url, "authorized": True},
    )
    assert res.status_code == 400


def test_direct_inspect_blocks_private_dns(client: TestClient):
    app.dependency_overrides[get_dns_resolver] = lambda: _private_resolver
    res = client.post(
        "/api/v1/media/direct/inspect",
        json={"url": "https://rebind.example.com/demo.mp4", "authorized": True},
    )
    assert res.status_code == 400


def test_direct_inspect_blocks_html_content_type(client: TestClient):
    app.dependency_overrides[get_http_transport] = lambda: httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=b"<html>not video</html>",
            headers={"Content-Type": "text/html"},
        )
    )
    res = client.post(
        "/api/v1/media/direct/inspect",
        json={"url": "https://cdn.example.com/demo.mp4", "authorized": True},
    )
    assert res.status_code == 502


def test_direct_inspect_returns_non_upscaling_qualities(client: TestClient, tmp_path: Path):
    sd_bytes = _make_synthetic_mp4(tmp_path, 320, 240, "sd.mp4")
    app.dependency_overrides[get_http_transport] = lambda: httpx.MockTransport(
        lambda request: httpx.Response(200, content=sd_bytes, headers={"Content-Type": "video/mp4"})
    )
    sd_res = client.post(
        "/api/v1/media/direct/inspect",
        json={"url": "https://cdn.example.com/sd.mp4?token=1", "authorized": True},
    )
    assert sd_res.status_code == 200
    sd_body = sd_res.json()
    assert sd_body["quality_label"] == "240p"
    assert sd_body["available_mp4_qualities"] == ["original"]
    assert sd_body["thumbnail_supported"] is True

    hd_bytes = _make_synthetic_mp4(tmp_path, 1280, 720, "hd.mp4")
    app.dependency_overrides[get_http_transport] = lambda: httpx.MockTransport(
        lambda request: httpx.Response(200, content=hd_bytes, headers={"Content-Type": "video/mp4"})
    )
    hd_res = client.post(
        "/api/v1/media/direct/inspect",
        json={"url": "https://cdn.example.com/hd.mp4", "authorized": True},
    )
    assert hd_res.status_code == 200
    hd_body = hd_res.json()
    assert hd_body["quality_label"] == "720p"
    assert hd_body["available_mp4_qualities"] == ["original", "720p", "480p", "360p"]
    assert hd_body["available_mp3_bitrates"] == ["128k", "192k", "256k", "320k"]


def test_direct_download_supports_mp4_mp3_and_thumbnail(client: TestClient, tmp_path: Path):
    hd_bytes = _make_synthetic_mp4(tmp_path, 1280, 720, "demo.mp4")
    app.dependency_overrides[get_http_transport] = lambda: httpx.MockTransport(
        lambda request: httpx.Response(200, content=hd_bytes, headers={"Content-Type": "video/mp4"})
    )

    mp4_res = client.post(
        "/api/v1/media/direct/download",
        json={
            "url": "https://cdn.example.com/demo.mp4",
            "authorized": True,
            "output_format": "mp4",
            "quality": "480p",
        },
    )
    assert mp4_res.status_code == 200
    assert mp4_res.headers["content-type"] == "video/mp4"
    assert "demo-480p.mp4" in mp4_res.headers["content-disposition"]
    assert len(mp4_res.content) > 0

    mp3_res = client.post(
        "/api/v1/media/direct/download",
        json={
            "url": "https://cdn.example.com/demo.mp4",
            "authorized": True,
            "output_format": "mp3",
            "bitrate": "128k",
        },
    )
    assert mp3_res.status_code == 200
    assert mp3_res.headers["content-type"] == "audio/mpeg"
    assert "demo.mp3" in mp3_res.headers["content-disposition"]
    assert len(mp3_res.content) > 0

    thumb_res = client.post(
        "/api/v1/media/direct/download",
        json={
            "url": "https://cdn.example.com/demo.mp4",
            "authorized": True,
            "output_format": "thumbnail",
            "timestamp_seconds": 0.5,
        },
    )
    assert thumb_res.status_code == 200
    assert thumb_res.headers["content-type"] == "image/jpeg"
    assert "demo-thumbnail.jpg" in thumb_res.headers["content-disposition"]
    assert thumb_res.content.startswith(b"\xff\xd8\xff")


def test_direct_download_requires_authorization(client: TestClient):
    res = client.post(
        "/api/v1/media/direct/download",
        json={
            "url": "https://cdn.example.com/demo.mp4",
            "authorized": False,
            "output_format": "mp4",
        },
    )
    assert res.status_code == 400