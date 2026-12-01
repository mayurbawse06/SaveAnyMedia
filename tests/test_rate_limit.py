from starlette.requests import Request

from app.core.rate_limit import InMemoryRateLimiter, get_client_ip


class FakeClock:
    def __init__(self, initial: float = 100.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _make_request(
    client_host: str = "198.51.100.10",
    headers: dict[str, str] | None = None,
) -> Request:
    raw_headers = [
        (k.lower().encode("latin-1"), v.encode("latin-1"))
        for k, v in (headers or {}).items()
    ]
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/v1/media/inspect",
        "headers": raw_headers,
        "client": (client_host, 12345),
    }
    return Request(scope)


def test_allows_requests_up_to_limit_then_blocks():
    clock = FakeClock()
    limiter = InMemoryRateLimiter(max_requests=3, window_seconds=60, clock=clock)

    assert limiter.check("198.51.100.1").remaining == 2
    assert limiter.check("198.51.100.1").remaining == 1
    assert limiter.check("198.51.100.1").remaining == 0

    blocked = limiter.check("198.51.100.1")
    assert blocked.allowed is False
    assert blocked.remaining == 0
    assert blocked.retry_after_seconds == 60


def test_allows_again_after_window_expires():
    clock = FakeClock()
    limiter = InMemoryRateLimiter(max_requests=2, window_seconds=10, clock=clock)

    assert limiter.check("client-a").allowed is True
    assert limiter.check("client-a").allowed is True
    assert limiter.check("client-a").allowed is False

    clock.advance(10.0)
    res = limiter.check("client-a")
    assert res.allowed is True
    assert res.remaining == 1


def test_tracks_clients_independently():
    clock = FakeClock()
    limiter = InMemoryRateLimiter(max_requests=1, window_seconds=60, clock=clock)

    assert limiter.check("client-a").allowed is True
    assert limiter.check("client-a").allowed is False
    assert limiter.check("client-b").allowed is True


def test_get_client_ip_ignores_spoofed_header_unless_trusted():
    req = _make_request(
        client_host="203.0.113.5",
        headers={"X-Forwarded-For": "1.2.3.4, 203.0.113.5"},
    )
    assert get_client_ip(req, trust_proxy_headers=False) == "203.0.113.5"
    assert get_client_ip(req, trust_proxy_headers=True) == "1.2.3.4"