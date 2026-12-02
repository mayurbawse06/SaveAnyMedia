
from pathlib import Path
import socket

import httpx
import pytest

from app.core.http_client import (
    SafeHTTPClientError,
    safe_download_to_file,
    safe_get_bytes,
    safe_get_json,
)


def _public_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _private_resolver(host, port, type=0):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]


def test_safe_get_json_returns_decoded_dict():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json={"title": "Demo Video", "author": "Creator"})
    )
    data = safe_get_json(
        "https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v=123&format=json",
        resolver=_public_resolver,
        transport=transport,
    )
    assert data == {"title": "Demo Video", "author": "Creator"}


def test_safe_get_bytes_follows_safe_public_redirect():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/old":
            return httpx.Response(302, headers={"Location": "https://www.youtube.com/new"})
        return httpx.Response(200, content=b"ok")

    result = safe_get_bytes(
        "https://www.youtube.com/old",
        resolver=_public_resolver,
        transport=httpx.MockTransport(handler),
    )
    assert result == b"ok"


def test_safe_get_bytes_blocks_redirect_to_private_ip():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            302,
            headers={"Location": "http://169.254.169.254/latest/meta-data/"},
        )
    )
    with pytest.raises(SafeHTTPClientError, match="Blocked unsafe redirect"):
        safe_get_bytes(
            "https://www.youtube.com/redirect",
            resolver=_public_resolver,
            transport=transport,
        )


def test_safe_get_bytes_blocks_private_dns():
    transport = httpx.MockTransport(lambda request: httpx.Response(200, content=b"secret"))
    with pytest.raises(SafeHTTPClientError, match="non-public IP"):
        safe_get_bytes(
            "https://rebind.example.com/data",
            resolver=_private_resolver,
            transport=transport,
        )


def test_safe_get_bytes_blocks_excessive_redirects():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(302, headers={"Location": "https://www.youtube.com/loop"})
    )
    with pytest.raises(SafeHTTPClientError, match="maximum redirects"):
        safe_get_bytes(
            "https://www.youtube.com/loop",
            max_redirects=2,
            resolver=_public_resolver,
            transport=transport,
        )


def test_safe_get_bytes_enforces_max_size_on_stream():
    def stream_chunks():
        for _ in range(4):
            yield b"x" * 300

    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=stream_chunks())
    )
    with pytest.raises(SafeHTTPClientError, match="maximum allowed size"):
        safe_get_bytes(
            "https://www.youtube.com/large",
            max_bytes=512,
            resolver=_public_resolver,
            transport=transport,
        )


def test_safe_get_bytes_handles_http_errors_and_timeouts():
    err_transport = httpx.MockTransport(lambda request: httpx.Response(404))
    with pytest.raises(SafeHTTPClientError, match="HTTP 404"):
        safe_get_bytes(
            "https://www.youtube.com/missing",
            resolver=_public_resolver,
            transport=err_transport,
        )

    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(SafeHTTPClientError, match="timed out"):
        safe_get_bytes(
            "https://www.youtube.com/slow",
            resolver=_public_resolver,
            transport=httpx.MockTransport(timeout_handler),
        )


@pytest.mark.parametrize("status_code", [403, 429, 500])
def test_safe_get_bytes_handles_upstream_error_statuses(status_code: int):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(status_code)
    )

    with pytest.raises(
        SafeHTTPClientError,
        match=f"HTTP {status_code}",
    ):
        safe_get_bytes(
            "https://www.youtube.com/upstream-error",
            resolver=_public_resolver,
            transport=transport,
        )


def test_safe_get_json_rejects_invalid_json():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"{invalid-json")
    )

    with pytest.raises(SafeHTTPClientError, match="not valid UTF-8 JSON"):
        safe_get_json(
            "https://www.youtube.com/oembed",
            resolver=_public_resolver,
            transport=transport,
        )


@pytest.mark.parametrize("payload", [b"[]", b"null", b'"text"', b"123"])
def test_safe_get_json_rejects_non_object_json(payload: bytes):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(200, content=payload)
    )

    with pytest.raises(SafeHTTPClientError, match="Expected a JSON object"):
        safe_get_json(
            "https://www.youtube.com/oembed",
            resolver=_public_resolver,
            transport=transport,
        )


def test_safe_get_bytes_handles_connection_errors():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection failed", request=request)

    with pytest.raises(SafeHTTPClientError, match="HTTP request failed"):
        safe_get_bytes(
            "https://www.youtube.com/unreachable",
            resolver=_public_resolver,
            transport=httpx.MockTransport(handler),
        )


@pytest.mark.parametrize("content_length", ["invalid", "-1"])
def test_safe_get_bytes_handles_invalid_content_length(content_length: str):
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=b"valid-data",
            headers={"Content-Length": content_length},
        )
    )

    result = safe_get_bytes(
        "https://www.youtube.com/content",
        resolver=_public_resolver,
        transport=transport,
    )

    assert result == b"valid-data"


def test_safe_download_to_file_saves_valid_media(tmp_path: Path):
    dest = tmp_path / "video.mp4"
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=b"fake-mp4-data",
            headers={"Content-Type": "video/mp4; charset=binary"},
        )
    )
    result = safe_download_to_file(
        "https://cdn.example.com/clip.mp4",
        dest,
        allowed_content_types=frozenset({"video/mp4"}),
        resolver=_public_resolver,
        transport=transport,
    )
    assert result.path == dest.resolve()
    assert result.content_type == "video/mp4"
    assert result.size_bytes == 13
    assert dest.read_bytes() == b"fake-mp4-data"


def test_safe_download_to_file_blocks_html_and_cleans_up(tmp_path: Path):
    dest = tmp_path / "bad.mp4"
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=b"<html>not a video</html>",
            headers={"Content-Type": "text/html"},
        )
    )
    with pytest.raises(SafeHTTPClientError, match="Unsupported Content-Type"):
        safe_download_to_file(
            "https://cdn.example.com/bad.mp4",
            dest,
            allowed_content_types=frozenset({"video/mp4"}),
            resolver=_public_resolver,
            transport=transport,
        )
    assert not dest.exists()


def test_safe_download_to_file_enforces_size_and_deletes_partial(tmp_path: Path):
    dest = tmp_path / "huge.mp4"

    def stream_chunks():
        for _ in range(4):
            yield b"a" * 300

    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=stream_chunks(),
            headers={"Content-Type": "video/mp4"},
        )
    )
    with pytest.raises(SafeHTTPClientError, match="maximum allowed size"):
        safe_download_to_file(
            "https://cdn.example.com/huge.mp4",
            dest,
            max_bytes=512,
            allowed_content_types=frozenset({"video/mp4"}),
            resolver=_public_resolver,
            transport=transport,
        )
    assert not dest.exists()


def test_safe_download_to_file_rejects_empty_response(tmp_path: Path):
    dest = tmp_path / "empty.mp4"
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            content=b"",
            headers={"Content-Type": "video/mp4"},
        )
    )
    with pytest.raises(SafeHTTPClientError, match="empty file"):
        safe_download_to_file(
            "https://cdn.example.com/empty.mp4",
            dest,
            allowed_content_types=frozenset({"video/mp4"}),
            resolver=_public_resolver,
            transport=transport,
        )
    assert not dest.exists()
