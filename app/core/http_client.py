import json
import socket
from typing import Any, Callable
from urllib.parse import urljoin

import httpx

from app.core.security import URLSecurityError, validate_url_structure, verify_public_dns

DEFAULT_USER_AGENT = "SaveAnyMediaBot/1.0 (+https://saveanymedia.com)"
REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})


class SafeHTTPClientError(RuntimeError):
    """Raised when an SSRF-protected outbound HTTP request fails or violates limits."""


def _validate_target(
    url: str,
    *,
    max_url_length: int,
    resolver: Callable[..., list],
) -> str:
    """Validate URL structure and verify its DNS resolves only to public IPs."""
    validated = validate_url_structure(url, max_length=max_url_length)
    port = validated.port or (443 if validated.scheme == "https" else 80)
    verify_public_dns(validated.hostname, port=port, resolver=resolver)
    return validated.normalized_url


def _parse_content_length(headers: httpx.Headers) -> int | None:
    """Safely parse Content-Length header when present."""
    raw = headers.get("content-length")
    if raw is None:
        return None
    try:
        value = int(raw.strip())
    except ValueError:
        return None
    return value if value >= 0 else None


def safe_get_bytes(
    url: str,
    *,
    timeout_seconds: float = 10.0,
    max_bytes: int = 512 * 1024,
    max_redirects: int = 3,
    max_url_length: int = 2048,
    headers: dict[str, str] | None = None,
    resolver: Callable[..., list] = socket.getaddrinfo,
    transport: httpx.BaseTransport | None = None,
) -> bytes:
    """Fetch bytes from a public HTTP(S) URL with SSRF, redirect, timeout, and size guards."""
    try:
        current_url = _validate_target(
            url,
            max_url_length=max_url_length,
            resolver=resolver,
        )
    except URLSecurityError as exc:
        raise SafeHTTPClientError(str(exc)) from exc

    request_headers = {
        "User-Agent": DEFAULT_USER_AGENT,
        "Accept": "application/json, text/plain;q=0.9, */*;q=0.1",
        **(headers or {}),
    }

    with httpx.Client(
        timeout=httpx.Timeout(timeout_seconds),
        follow_redirects=False,
        trust_env=False,
        transport=transport,
    ) as client:
        for attempt in range(max_redirects + 1):
            try:
                with client.stream("GET", current_url, headers=request_headers) as response:
                    if response.status_code in REDIRECT_STATUS_CODES:
                        if attempt >= max_redirects:
                            raise SafeHTTPClientError(
                                f"Exceeded maximum redirects ({max_redirects})."
                            )
                        location = response.headers.get("location")
                        if not location:
                            raise SafeHTTPClientError("Redirect response missing Location header.")
                        next_url = urljoin(current_url, location)
                        try:
                            current_url = _validate_target(
                                next_url,
                                max_url_length=max_url_length,
                                resolver=resolver,
                            )
                        except URLSecurityError as exc:
                            raise SafeHTTPClientError(f"Blocked unsafe redirect: {exc}") from exc
                        continue

                    if response.status_code >= 400:
                        raise SafeHTTPClientError(
                            f"Upstream server returned HTTP {response.status_code}."
                        )

                    content_length = _parse_content_length(response.headers)
                    if content_length is not None and content_length > max_bytes:
                        raise SafeHTTPClientError(
                            f"Response exceeds maximum allowed size ({max_bytes} bytes)."
                        )

                    chunks: list[bytes] = []
                    total_bytes = 0
                    for chunk in response.iter_bytes():
                        total_bytes += len(chunk)
                        if total_bytes > max_bytes:
                            raise SafeHTTPClientError(
                                f"Response exceeds maximum allowed size ({max_bytes} bytes)."
                            )
                        chunks.append(chunk)

                    return b"".join(chunks)

            except httpx.TimeoutException as exc:
                raise SafeHTTPClientError("Upstream request timed out.") from exc
            except httpx.HTTPError as exc:
                raise SafeHTTPClientError(f"HTTP request failed: {exc}") from exc

    raise SafeHTTPClientError(f"Exceeded maximum redirects ({max_redirects}).")


def safe_get_json(
    url: str,
    *,
    timeout_seconds: float = 10.0,
    max_bytes: int = 512 * 1024,
    max_redirects: int = 3,
    max_url_length: int = 2048,
    headers: dict[str, str] | None = None,
    resolver: Callable[..., list] = socket.getaddrinfo,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Fetch and decode a JSON object safely from a public HTTP(S) URL."""
    raw = safe_get_bytes(
        url,
        timeout_seconds=timeout_seconds,
        max_bytes=max_bytes,
        max_redirects=max_redirects,
        max_url_length=max_url_length,
        headers=headers,
        resolver=resolver,
        transport=transport,
    )
    try:
        decoded = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SafeHTTPClientError("Upstream response was not valid UTF-8 JSON.") from exc

    if not isinstance(decoded, dict):
        raise SafeHTTPClientError("Expected a JSON object from upstream.")

    return decoded