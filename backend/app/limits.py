import hashlib
import os
from functools import lru_cache

from fastapi.responses import JSONResponse
from redis import Redis


@lru_cache
def limit_store():
    return Redis.from_url(
        os.getenv("REDIS_URL", "redis://localhost:6379/0"),
        socket_connect_timeout=1,
        socket_timeout=1,
    )


SCRIPT = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], 60) end
return count
"""


def reject(content, status_code, headers=None):
    return JSONResponse(
        content,
        status_code=status_code,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            **(headers or {}),
        },
    )


async def security_middleware(request, call_next):
    path = request.url.path
    if path.startswith("/api/v1/") and path not in {"/api/v1/health", "/api/v1/ready"}:
        length = request.headers.get("content-length")
        if length and (not length.isdigit() or int(length) > 25 * 1024 * 1024):
            return reject({"detail": "Request exceeds 25 MB"}, status_code=413)
        if (
            request.method != "OPTIONS"
            and os.getenv("RATE_LIMIT_ENABLED", "true").lower() == "true"
        ):
            address = request.client.host if request.client else "unknown"
            token = request.headers.get("authorization", "")
            identity = hashlib.sha256((address + token).encode()).hexdigest()
            auth = path in {"/api/v1/auth/login", "/api/v1/auth/register"}
            if auth:
                identity = hashlib.sha256(address.encode()).hexdigest()
            group = (
                "auth"
                if auth
                else "ai"
                if path.startswith(("/api/v1/ai/", "/api/v1/assistant/chat"))
                else "api"
            )
            maximum = 10 if auth else 20 if group == "ai" else 240
            try:
                from starlette.concurrency import run_in_threadpool

                ip_key = hashlib.sha256(address.encode()).hexdigest()
                ip_count = await run_in_threadpool(
                    limit_store().eval, SCRIPT, 1, f"civicassist:limit:ip:{ip_key}"
                )
                count = await run_in_threadpool(
                    limit_store().eval, SCRIPT, 1, f"civicassist:limit:{group}:{identity}"
                )
            except Exception:
                return reject(
                    {"detail": "Request limiter unavailable; retry shortly"}, status_code=503
                )
            if count > maximum or ip_count > int(os.getenv("API_IP_LIMIT", "600")):
                return reject(
                    {"detail": "Too many requests; retry in one minute"},
                    status_code=429,
                    headers={"Retry-After": "60"},
                )
    response = await call_next(request)
    if path.startswith("/api/v1/"):
        response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response
