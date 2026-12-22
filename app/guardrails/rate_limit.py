"""Per-visitor rate limiting for endpoints that spend money (Gemini) or API quota.

Counters live in memory, so they reset when the server restarts and are not shared between
processes. That is fine for a single free Render instance; for more, move them to Redis or the DB.
"""

import math
import threading
import time
from collections import defaultdict, deque
from typing import Callable

from fastapi import HTTPException, Request

MAX_TRACKED_VISITORS = 10_000


class SlidingWindowLimiter:
    """Allows at most `max_calls` per visitor within any `window_seconds` period."""

    def __init__(
        self, max_calls: int, window_seconds: int, clock: Callable[[], float] = time.monotonic
    ):
        self.max_calls = max_calls
        self.window_seconds = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, visitor: str) -> float:
        """Counts a call and returns 0 if allowed, or the seconds to wait if the limit is hit."""
        now = self._clock()
        with self._lock:
            hits = self._hits[visitor]
            while hits and now - hits[0] >= self.window_seconds:
                hits.popleft()
            if len(hits) >= self.max_calls:
                return self.window_seconds - (now - hits[0])
            hits.append(now)
            if len(self._hits) > MAX_TRACKED_VISITORS:
                self._prune(now)
            return 0.0

    def _prune(self, now: float) -> None:
        """Forgets visitors with no calls inside the window, so memory can't grow without bound."""
        stale = [v for v, hits in self._hits.items() if not hits or now - hits[-1] >= self.window_seconds]
        for visitor in stale:
            del self._hits[visitor]


def _describe_wait(seconds: int) -> str:
    if seconds < 90:
        return f"{seconds} seconds"
    if seconds < 5400:
        return f"{math.ceil(seconds / 60)} minutes"
    return f"{math.ceil(seconds / 3600)} hours"


def rate_limit(max_calls: int, window_seconds: int, what: str = "requests"):
    """Builds a FastAPI dependency: `@api.post("/x", dependencies=[Depends(rate_limit(5, 60))])`."""
    
    limiter = SlidingWindowLimiter(max_calls, window_seconds)

    def dependency(request: Request) -> None:
        visitor = request.client.host if request.client else "unknown"
        wait = limiter.check(visitor)
        if wait > 0:
            seconds = math.ceil(wait)
            raise HTTPException(
                status_code=429,
                detail=f"Too many {what}. Please try again in {_describe_wait(seconds)}.",
                headers={"Retry-After": str(seconds)},
            )

    dependency.limiter = limiter  # exposed so tests can inspect it
    return dependency