import socket
import pytest

from app.core.security import (
    URLSecurityError,
    is_public_ip,
    validate_url_structure,
    verify_public_dns,
)


def test_accepts_and_normalizes_valid_https_url():
    result = validate_url_structure("  HTTPS://WWW.YouTube.com/watch?v=abc123#section  ")
    assert result.scheme == "https"
    assert result.hostname == "www.youtube.com"
    assert result.normalized_url == "https://www.youtube.com/watch?v=abc123"


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "   ",
        "file:///C:/Windows/win.ini",
        "ftp://example.com/file.mp4",
        "javascript:alert(1)",
        "https://youtube.com@evil.com/watch?v=1",
        "https://:@evil.com/watch?v=1",
        "http://localhost/admin",
        "http://api.localhost/health",
        "http://nas.local/video.mp4",
        "http://127.0.0.1/health",
        "http://[::1]/health",
        "http://169.254.169.254/latest/meta-data/",
        "https://www.youtube.com:8000/watch?v=1",
        "https://www.youtube.com:invalid/watch?v=1",
        "https://www.youtube.com/watch?v=1\nHost: evil.com",
    ],
)
def test_rejects_unsafe_or_malformed_urls(bad_url: str):
    with pytest.raises(URLSecurityError):
        validate_url_structure(bad_url)


def test_rejects_oversized_url():
    long_url = "https://www.youtube.com/watch?v=" + ("a" * 2050)
    with pytest.raises(URLSecurityError):
        validate_url_structure(long_url, max_length=2048)


@pytest.mark.parametrize(
    ("ip", "expected"),
    [
        ("127.0.0.1", False),
        ("10.0.0.5", False),
        ("172.16.0.1", False),
        ("192.168.1.10", False),
        ("169.254.169.254", False),
        ("0.0.0.0", False),
        ("::1", False),
        ("::ffff:127.0.0.1", False),
        ("::ffff:169.254.169.254", False),
        ("142.250.190.78", True),
        ("2606:4700:4700::1111", True),
    ],
)
def test_is_public_ip(ip: str, expected: bool):
    assert is_public_ip(ip) is expected


def test_verify_public_dns_blocks_private_resolution():
    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

    with pytest.raises(URLSecurityError):
        verify_public_dns("rebind.example.com", resolver=fake_resolver)


def test_verify_public_dns_allows_public_resolution():
    def fake_resolver(host, port, type=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.190.78", port))]

    assert verify_public_dns("www.youtube.com", resolver=fake_resolver) == ["142.250.190.78"]