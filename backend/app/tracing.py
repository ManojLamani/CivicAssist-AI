import json
import logging
import sys
from datetime import UTC, datetime
from time import perf_counter
from uuid import UUID, uuid4

from prometheus_client import Counter, Histogram
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import PlainTextResponse

logger = logging.getLogger("civicassist.requests")
logger.setLevel(logging.INFO)
logger.addHandler(logging.StreamHandler(sys.stdout))
logger.propagate = False

requests = Counter(
    "civicassist_http_requests_total", "HTTP responses by route and status.", ["route", "status"]
)
latency = Histogram(
    "civicassist_http_request_duration_seconds", "HTTP request duration by route.", ["route"]
)


def request_id(scope):
    value = Headers(scope=scope).get("x-request-id", "")
    try:
        if len(value) == 36 and str(UUID(value)) == value.lower():
            return value
    except ValueError:
        pass
    return str(uuid4())


async def server_error(request: Request, exc: Exception):
    # Starlette handles uncaught exceptions outside the user middleware stack.
    return PlainTextResponse(
        "Internal Server Error", status_code=500, headers={"X-Request-ID": request.state.request_id}
    )


class RequestTracingMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        started = perf_counter()
        trace_id = request_id(scope)
        scope.setdefault("state", {})["request_id"] = trace_id
        status = 500

        async def traced_send(message):
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                MutableHeaders(scope=message)["X-Request-ID"] = trace_id
            await send(message)

        try:
            await self.app(scope, receive, traced_send)
        finally:
            elapsed = perf_counter() - started
            route = getattr(scope.get("route"), "path", None)
            requests.labels(route or "unmatched", str(status)).inc()
            latency.labels(route or "unmatched").observe(elapsed)
            level = logging.ERROR if status >= 500 else logging.INFO
            event = {
                "timestamp": datetime.now(UTC).isoformat(),
                "level": logging.getLevelName(level),
                "event": "http_request",
                "request_id": trace_id,
                "method": scope["method"],
                "route": route,
                "status": status,
                "duration_ms": round(elapsed * 1000, 2),
            }
            logger.log(level, json.dumps(event))
