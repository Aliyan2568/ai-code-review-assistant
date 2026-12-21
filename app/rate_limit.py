"""In-memory rate limiting for the endpoints that call the AI model.

Each client IP address may make RATE_LIMIT_PER_MINUTE review requests in any
60-second window. Set it to 0 to turn limiting off. The counters live in this process only, which is enough for
a single uvicorn worker; run several workers and each keeps its own count.
"""

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException, Request, status

from app.config import get_settings

WINDOW_SECONDS = 60.0


class RateLimiter:
    """Thread-safe sliding-window limiter tracking request timestamps per client."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, client_id: str, limit: int) -> float | None:
        """Record a request. Returns None if allowed, else seconds until the next slot."""
        now = self._clock()
        with self._lock:
            hits = self._hits[client_id]
            while hits and now - hits[0] >= WINDOW_SECONDS:
                hits.popleft()
            if len(hits) >= limit:
                return WINDOW_SECONDS - (now - hits[0])
            hits.append(now)
            return None

    def reset(self) -> None:
        """Forget all recorded hits (used by tests)."""
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def client_id(request: Request) -> str:
    """Return the key used to rate-limit this request: the client IP."""
    # Keyed by IP, not by a client-supplied header, so the limit cannot be dodged.
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request) -> None:
    """FastAPI dependency: 429 once a client exceeds its per-minute review quota."""
    limit = get_settings().rate_limit_per_minute
    if limit <= 0:
        return
    retry_after = limiter.check(client_id(request), limit)
    if retry_after is not None:
        seconds = max(1, int(retry_after + 0.999))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded: {limit} reviews per minute. Try again in {seconds}s.",
            headers={"Retry-After": str(seconds)},
        )
