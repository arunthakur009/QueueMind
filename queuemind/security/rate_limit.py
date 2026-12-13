"""Thread-safe sliding-window rate limiter for authentication and API routes."""

import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter keyed by (scope, client_key)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}

    def check(
        self,
        *,
        scope: str,
        client_key: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, int]:
        """Record an attempt if under limit; return (allowed, retry_after_seconds)."""
        now = time.monotonic()
        cutoff = now - window_seconds
        key = (scope, client_key)

        with self._lock:
            dq = self._buckets.setdefault(key, deque())
            while dq and dq[0] <= cutoff:
                dq.popleft()

            if len(self._buckets) > 10_000:
                stale_keys = [
                    k for k, vals in self._buckets.items() if not vals or vals[-1] <= cutoff
                ]
                for stale in stale_keys:
                    del self._buckets[stale]
                dq = self._buckets.setdefault(key, deque())

            if len(dq) >= limit:
                retry_after = max(1, int(dq[0] + window_seconds - now) + 1)
                return False, retry_after

            dq.append(now)
            return True, 0

    def clear(self) -> None:
        """Reset all rate-limiter buckets (used in tests)."""
        with self._lock:
            self._buckets.clear()
