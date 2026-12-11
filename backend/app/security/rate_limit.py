"""
app/security/rate_limit.py
Per-client request limits (sliding window, in memory).

Stops password guessing on the login endpoints, runaway OCR uploads, and
scripts burning the paid AI (Groq) quota. Limits are per client IP; behind a
reverse proxy or tunnel set TRUST_PROXY_HEADERS=true so the real client IP from
X-Forwarded-For is used instead of the proxy's.

In-memory means the counters are per API process and reset on restart, which
is fine for a single server. With several workers, move the buckets to Redis.
"""

from __future__ import annotations

import re
import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Deque, Dict, List, Optional, Tuple

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


@dataclass(frozen=True)
class Rule:
    name: str
    pattern: re.Pattern
    limit: int          # requests allowed...
    window_s: int       # ...per this many seconds
    methods: Tuple[str, ...] = ("POST", "PUT", "PATCH", "DELETE")


# First matching rule wins; every /api/v1 request also counts towards DEFAULT.
RULES: List[Rule] = [
    Rule("auth", re.compile(r"^/api/v1/auth/.*(/login|/register|/2fa|/google/verify|/google/onboard|/change-password)$"), 10, 60),
    Rule("refresh", re.compile(r"^/api/v1/auth/.*/refresh$"), 30, 60),
    Rule("upload", re.compile(r"^/api/v1/ingest$"), 10, 60),
    Rule("ai", re.compile(r"^/api/v1/(interview/transcribe|interview/analyze-vision-frame|score/[^/]+|live/[^/]+/offer)$"), 30, 60),
    Rule("liveness", re.compile(r"^/api/v1/biometric/liveness/challenge$"), 10, 60),
]
DEFAULT = Rule("default", re.compile(r"^/api/v1/"), 300, 60, methods=("GET", "POST", "PUT", "PATCH", "DELETE"))


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: Dict[Tuple[str, str], Deque[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: Tuple[str, str], limit: int, window_s: int, now: Optional[float] = None) -> Optional[int]:
        """Record a request. Returns None if allowed, else seconds until the next one is allowed."""
        now = time.monotonic() if now is None else now
        with self._lock:
            q = self._hits.setdefault(key, deque())
            while q and q[0] <= now - window_s:
                q.popleft()
            if len(q) >= limit:
                return max(1, int(q[0] + window_s - now) + 1)
            q.append(now)
            if len(self._hits) > 50_000:   # bound memory: drop idle clients
                for k in [k for k, v in self._hits.items() if not v or v[-1] <= now - 3600]:
                    del self._hits[k]
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


LIMITER = SlidingWindowLimiter()


def client_ip(request: Request, trust_proxy: bool) -> str:
    if trust_proxy:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rules_for(path: str, method: str) -> List[Rule]:
    matched = [r for r in RULES if method in r.methods and r.pattern.match(path)][:1]
    if method in DEFAULT.methods and DEFAULT.pattern.match(path):
        matched.append(DEFAULT)
    return matched


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, enabled: bool = True, trust_proxy: bool = False, limiter: SlidingWindowLimiter = LIMITER):
        super().__init__(app)
        self.enabled = enabled
        self.trust_proxy = trust_proxy
        self.limiter = limiter

    async def dispatch(self, request: Request, call_next):
        if not self.enabled or request.method == "OPTIONS":
            return await call_next(request)
        ip = client_ip(request, self.trust_proxy)
        for rule in rules_for(request.url.path, request.method):
            retry = self.limiter.hit((rule.name, ip), rule.limit, rule.window_s)
            if retry is not None:
                return JSONResponse(
                    status_code=429,
                    content={"detail": f"Too many requests. Please wait {retry} seconds and try again."},
                    headers={"Retry-After": str(retry)},
                )
        return await call_next(request)
