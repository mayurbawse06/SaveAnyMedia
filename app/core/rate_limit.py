from collections import deque
from dataclasses import dataclass
from functools import lru_cache
import math
import threading
import time
from typing import Callable

from fastapi import Depends, HTTPException, Request, status

from app.core.config import Settings, get_settings


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of checking a client against the sliding window."""

    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class InMemoryRateLimiter:
    """Thread-safe sliding-window rate limiter keyed by client IP."""

    def __init__(
        self,
        max_requests: int = 30,
        window_seconds: int = 60,
        max_clients: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_requests < 1 or window_seconds < 1:
            raise ValueError("max_requests and window_seconds must be at least 1.")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_clients = max_clients
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def _prune_expired(self, cutoff: float) -> None:
        """Remove expired timestamps and empty buckets to bound memory."""
        stale_keys: list[str] = []
        for key, bucket in self._buckets.items():
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                stale_keys.append(key)
        for key in stale_keys:
            del self._buckets[key]

    def check(self, client_key: str) -> RateLimitResult:
        """Allow the request if under limit, or return retry cooldown."""
        now = self._clock()
        cutoff = now - self.window_seconds

        with self._lock:
            if client_key not in self._buckets and len(self._buckets) >= self.max_clients:
                self._prune_expired(cutoff)
                if len(self._buckets) >= self.max_clients:
                    oldest_key = next(iter(self._buckets))
                    del self._buckets[oldest_key]

            bucket = self._buckets.setdefault(client_key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                retry_after = max(1, math.ceil(bucket[0] + self.window_seconds - now))
                return RateLimitResult(
                    allowed=False,
                    limit=self.max_requests,
                    remaining=0,
                    retry_after_seconds=retry_after,
                )

            bucket.append(now)
            return RateLimitResult(
                allowed=True,
                limit=self.max_requests,
                remaining=self.max_requests - len(bucket),
                retry_after_seconds=0,
            )

    def reset(self) -> None:
        """Clear all tracked client windows."""
        with self._lock:
            self._buckets.clear()


def get_client_ip(request: Request, trust_proxy_headers: bool = False) -> str:
    """Return client IP without trusting spoofable headers unless behind a trusted proxy."""
    if trust_proxy_headers:
        forwarded_for = request.headers.get("x-forwarded-for")
        if forwarded_for:
            first_ip = forwarded_for.split(",", 1)[0].strip()
            if first_ip:
                return first_ip

    if request.client and request.client.host:
        return request.client.host

    return "unknown"


@lru_cache
def get_rate_limiter() -> InMemoryRateLimiter:
    """Return a cached rate limiter configured from Settings."""
    settings = get_settings()
    return InMemoryRateLimiter(
        max_requests=settings.RATE_LIMIT_REQUESTS,
        window_seconds=settings.RATE_LIMIT_WINDOW_SECONDS,
    )


def enforce_rate_limit(
    request: Request,
    settings: Settings = Depends(get_settings),
    limiter: InMemoryRateLimiter = Depends(get_rate_limiter),
) -> None:
    """FastAPI dependency that rejects requests exceeding the per-IP rate limit."""
    client_ip = get_client_ip(
        request,
        trust_proxy_headers=settings.TRUST_PROXY_HEADERS,
    )
    result = limiter.check(client_ip)
    if not result.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please wait before trying again.",
            headers={"Retry-After": str(result.retry_after_seconds)},
        )