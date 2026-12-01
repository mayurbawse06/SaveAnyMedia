from dataclasses import dataclass
import ipaddress
import socket
from typing import Callable
from urllib.parse import SplitResult, urlsplit, urlunsplit

ALLOWED_SCHEMES = frozenset({"http", "https"})
ALLOWED_PORTS = frozenset({80, 443})


class URLSecurityError(ValueError):
    """Raised when a URL fails structural or SSRF security checks."""


@dataclass(frozen=True)
class ValidatedURL:
    """Normalized components of a structurally safe URL."""

    raw_url: str
    normalized_url: str
    scheme: str
    hostname: str
    port: int | None
    path: str
    query: str


def _unwrap_ip(raw_ip: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    """Parse an IP string and unwrap IPv4-mapped IPv6 addresses."""
    clean_ip = raw_ip.split("%", 1)[0]
    ip = ipaddress.ip_address(clean_ip)
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def is_public_ip(raw_ip: str) -> bool:
    """Return True only if raw_ip parses to a globally routable public IP."""
    try:
        ip = _unwrap_ip(raw_ip)
    except ValueError:
        return False

    return bool(
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def _is_ip_literal(hostname: str) -> bool:
    """Return True if hostname is an IPv4 or IPv6 address literal."""
    try:
        _unwrap_ip(hostname)
        return True
    except ValueError:
        return False


def validate_url_structure(url: str, max_length: int = 2048) -> ValidatedURL:
    """Validate URL syntax and reject obvious SSRF/smuggling patterns."""
    if not isinstance(url, str):
        raise URLSecurityError("URL must be a string.")

    cleaned = url.strip()
    if not cleaned:
        raise URLSecurityError("URL cannot be empty.")

    if len(cleaned) > max_length:
        raise URLSecurityError(f"URL exceeds maximum length of {max_length} characters.")

    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in cleaned):
        raise URLSecurityError("URL contains whitespace or control characters.")

    parsed: SplitResult = urlsplit(cleaned)
    scheme = parsed.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise URLSecurityError("Only http and https URLs are supported.")

    if parsed.username is not None or parsed.password is not None:
        raise URLSecurityError("URLs containing credentials are not allowed.")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise URLSecurityError("URL must contain a valid hostname.")

    if hostname == "localhost" or hostname.endswith(".localhost") or hostname.endswith(".local"):
        raise URLSecurityError("Localhost and internal hostnames are not allowed.")

    try:
        port = parsed.port
    except ValueError as exc:
        raise URLSecurityError("URL contains an invalid port.") from exc

    if port is not None and port not in ALLOWED_PORTS:
        raise URLSecurityError("Only standard HTTP/HTTPS ports (80, 443) are allowed.")

    if _is_ip_literal(hostname):
        raise URLSecurityError("Direct IP address URLs are not allowed.")

    netloc = hostname if port is None else f"{hostname}:{port}"
    path = parsed.path or "/"
    normalized_url = urlunsplit((scheme, netloc, path, parsed.query, ""))

    return ValidatedURL(
        raw_url=url,
        normalized_url=normalized_url,
        scheme=scheme,
        hostname=hostname,
        port=port,
        path=path,
        query=parsed.query,
    )


def verify_public_dns(
    hostname: str,
    port: int = 443,
    resolver: Callable[..., list] = socket.getaddrinfo,
) -> list[str]:
    """Resolve hostname and confirm every returned IP address is publicly routable."""
    try:
        records = resolver(hostname, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise URLSecurityError(f"Could not resolve hostname '{hostname}'.") from exc

    resolved_ips: list[str] = []
    for record in records:
        sockaddr = record[4]
        if not sockaddr:
            continue
        ip_str = sockaddr[0]
        if not is_public_ip(ip_str):
            raise URLSecurityError("Resolved host points to a non-public IP address.")
        if ip_str not in resolved_ips:
            resolved_ips.append(ip_str)

    if not resolved_ips:
        raise URLSecurityError(f"No valid IP addresses found for '{hostname}'.")

    return resolved_ips