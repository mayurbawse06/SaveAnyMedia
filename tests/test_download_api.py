from pathlib import Path
import socket
import subprocess

from fastapi.testclient import TestClient
import httpx
import pytest

from app.core.config import Settings, get_settings
from app.core.rate_limit import InMemoryRateLimiter, get_rate_limiter
from app.main import app
from app.routes.media import get_dns_resolver, get_http_transport


def _public_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _make_oembed_and_image_transport(image_bytes: bytes) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if "oembed" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "title": "Demo Video",
                    "thumbnail_url": "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg",
                },
            )
        return httpx.Response(200, content=image_bytes)

    return httpx.MockTransport(handler)


@pytest.fixture
def client():
    limiter = InMemoryRateLimiter(max_requests=30, window_seconds=60)
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_dns_resolver] = lambda: _public_resolver
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture
def sample_mp4_bytes(tmp_path: Path) -> bytes:
    out = tmp_path / "sample.mp4"
    cmd = [
        "ffmpeg",
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "testsrc=duration=1:size=320x240:rate=15",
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
    ]
    subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    return out.read_bytes()


def test_thumbnail_download_returns_jpeg_attachment(client: TestClient):
    fake_jpeg = b"\xff\xd8\xff\xe0" + b"0" * 64
    app.dependency_overrides[get_http_transport] = lambda: _make_oembed_and_image_transport(fake_jpeg)

    res = client.post(
        "/api/v1/media/thumbnail-download",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "image/jpeg"
    assert "saveanymedia-youtube-thumbnail.jpg" in res.headers["content-disposition"]
    assert res.content == fake_jpeg


def test_thumbnail_download_blocks_svg_or_html_payload(client: TestClient):
    app.dependency_overrides[get_http_transport] = lambda: _make_oembed_and_image_transport(
        b"<svg><script>alert(1)</script></svg>"
    )

    res = client.post(
        "/api/v1/media/thumbnail-download",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert res.status_code == 502


def test_thumbnail_download_returns_404_when_platform_has_no_oembed(client: TestClient):
    res = client.post(
        "/api/v1/media/thumbnail-download",
        json={"url": "https://www.instagram.com/reel/C12345/"},
    )
    assert res.status_code == 404


def test_convert_mp3_returns_downloadable_mp3(client: TestClient, sample_mp4_bytes: bytes):
    res = client.post(
        "/api/v1/media/convert/mp3",
        files={"file": ("my clip!!.mp4", sample_mp4_bytes, "video/mp4")},
        data={"bitrate": "128k"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "audio/mpeg"
    assert "my_clip.mp3" in res.headers["content-disposition"]
    assert len(res.content) > 0


def test_convert_thumbnail_returns_downloadable_jpeg(client: TestClient, sample_mp4_bytes: bytes):
    res = client.post(
        "/api/v1/media/convert/thumbnail",
        files={"file": ("demo.mp4", sample_mp4_bytes, "video/mp4")},
        data={"timestamp_seconds": "0.5"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "image/jpeg"
    assert "demo-thumbnail.jpg" in res.headers["content-disposition"]
    assert res.content.startswith(b"\xff\xd8\xff")


def test_convert_mp4_returns_downloadable_mp4(client: TestClient, sample_mp4_bytes: bytes):
    res = client.post(
        "/api/v1/media/convert/mp4",
        files={"file": ("demo.mp4", sample_mp4_bytes, "video/mp4")},
        data={"quality": "360p"},
    )
    assert res.status_code == 200
    assert res.headers["content-type"] == "video/mp4"
    assert "demo-360p.mp4" in res.headers["content-disposition"]
    assert len(res.content) > 0


def test_convert_rejects_unsupported_extension(client: TestClient):
    res = client.post(
        "/api/v1/media/convert/mp3",
        files={"file": ("payload.exe", b"MZ...", "application/octet-stream")},
        data={"bitrate": "192k"},
    )
    assert res.status_code == 400


def test_convert_rejects_oversized_upload(client: TestClient):
    app.dependency_overrides[get_settings] = lambda: Settings(MAX_MEDIA_FILE_SIZE_MB=1)
    oversized = b"0" * (1024 * 1024 + 1024)

    res = client.post(
        "/api/v1/media/convert/mp3",
        files={"file": ("big.mp4", oversized, "video/mp4")},
        data={"bitrate": "192k"},
    )
    assert res.status_code == 413