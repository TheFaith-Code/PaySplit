"""Small fixed-window rate limiter. In-memory, so it is per process."""

import threading
import time

from fastapi import HTTPException, Request

from app.core.config import settings

WINDOW_SECONDS = 60
_lock = threading.Lock()
_hits: dict[str, tuple[float, int]] = {}  # key -> (window start, count)


def reset() -> None:
    """Clear all counters (used by tests)."""
    with _lock:
        _hits.clear()


def auth_rate_limit(request: Request) -> None:
    limit = settings.auth_rate_limit_per_minute
    if limit <= 0:
        return
    ip = request.client.host if request.client else "unknown"
    key = f"{ip}:{request.url.path}"
    now = time.monotonic()
    with _lock:
        if len(_hits) > 10_000:  # drop expired keys so the dict cannot grow forever
            for k, (start, _) in list(_hits.items()):
                if now - start >= WINDOW_SECONDS:
                    del _hits[k]
        start, count = _hits.get(key, (now, 0))
        if now - start >= WINDOW_SECONDS:
            start, count = now, 0
        count += 1
        _hits[key] = (start, count)
        if count > limit:
            retry_after = max(1, int(WINDOW_SECONDS - (now - start)))
            raise HTTPException(429, "Too many attempts. Try again later.",
                                headers={"Retry-After": str(retry_after)})
