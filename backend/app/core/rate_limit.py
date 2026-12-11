from collections import defaultdict, deque
import time
import uuid

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import settings


class InMemorySlidingWindowLimiter:
    """Thread/async-safe per-process sliding window rate limiter (60s window)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def clear(self) -> None:
        self._hits.clear()

    def check_and_record(self, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket = self._hits[key]
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, int(window_seconds - (now - bucket[0])))
            return False, retry_after
        bucket.append(now)
        return True, 0


rate_limiter = InMemorySlidingWindowLimiter()


class SecurityAndRateLimitMiddleware(BaseHTTPMiddleware):
    """Applies security headers, X-Correlation-ID, and targeted rate limits."""

    async def dispatch(self, request: Request, call_next) -> Response:
        correlation_id = request.headers.get("x-correlation-id") or str(uuid.uuid4())
        path = request.url.path

        if settings.RATE_LIMIT_ENABLED and request.method != "OPTIONS":
            # nginx overwrites X-Real-IP with the peer address; the first X-Forwarded-For
            # entry is whatever the client sent, so it cannot key a rate limit.
            client_ip = (
                request.headers.get("x-real-ip", "").strip()
                or request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
                or (request.client.host if request.client else "unknown")
            )
            limit: int | None = None
            bucket_prefix = ""
            if path in ("/api/v1/auth/login", "/api/v1/auth/register"):
                limit = settings.RATE_LIMIT_AUTH_PER_MINUTE
                bucket_prefix = "auth"
            elif path in ("/api/v1/subdomains/check", "/api/v1/subdomains/reserve"):
                limit = settings.RATE_LIMIT_SUBDOMAIN_PER_MINUTE
                bucket_prefix = "subdomain"
            elif path in ("/api/v1/domains/check", "/api/v1/domains/orders"):
                limit = settings.RATE_LIMIT_DOMAIN_PER_MINUTE
                bucket_prefix = "domain"

            if limit is not None:
                allowed, retry_after = rate_limiter.check_and_record(
                    f"{bucket_prefix}:{client_ip}",
                    limit=limit,
                )
                if not allowed:
                    return JSONResponse(
                        status_code=429,
                        content={
                            "detail": "Demasiadas solicitudes. Intente nuevamente en unos segundos."
                        },
                        headers={
                            "Retry-After": str(retry_after),
                            "X-Correlation-ID": correlation_id,
                        },
                    )

        response = await call_next(request)
        response.headers["X-Correlation-ID"] = correlation_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response
