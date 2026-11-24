"""In-memory sliding-window rate limiter for auth endpoints.

The deployment runs a single instance with a single uvicorn worker, so an
in-process limiter is enough. It keys both by client IP and by email so an
attacker cannot dodge the limit by rotating one of the two.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from fastapi import Request


def client_ip(request: Request) -> str:
    """Best-effort client IP, honouring the proxy header Render sets.

    ``X-Forwarded-For`` is only trustworthy behind a proxy that overwrites it
    (Render does); the left-most entry is the original client.
    """
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    real_ip = request.headers.get("x-real-ip")
    if real_ip:
        return real_ip.strip()
    return request.client.host if request.client else "unknown"


class SlidingWindowRateLimiter:
    """Allow at most ``max_attempts`` recorded hits per ``window_seconds`` per key."""

    def __init__(self, max_attempts: int, window_seconds: int) -> None:
        self.max_attempts = max(1, max_attempts)
        self.window_seconds = max(1, window_seconds)
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        hits = self._hits.get(key)
        if hits is None:
            hits = deque()
            self._hits[key] = hits
        cutoff = now - self.window_seconds
        while hits and hits[0] <= cutoff:
            hits.popleft()
        return hits

    def is_limited(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            return len(self._prune(key, now)) >= self.max_attempts

    def retry_after(self, key: str) -> int:
        """Seconds until the oldest recorded attempt falls out of the window."""
        now = time.monotonic()
        with self._lock:
            hits = self._prune(key, now)
            if not hits:
                return 0
            return max(1, int(self.window_seconds - (now - hits[0])) + 1)

    def record(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            self._prune(key, now).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()
