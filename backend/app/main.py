import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from prometheus_client import start_http_server
from sqlalchemy import text

from app.admin import router as admin_router
from app.auth import router as auth_router
from app.body_limit import BodyLimitMiddleware
from app.community import router as community_router
from app.complaints import router as complaint_router
from app.config import get_auth_settings
from app.database import get_engine
from app.evaluation import router as evaluation_router
from app.evidence import router as evidence_router
from app.intelligence import router as intelligence_router
from app.knowledge import router as knowledge_router
from app.limits import limit_store, security_middleware
from app.operator import router as operator_router
from app.responsibilities import router as responsibility_router
from app.tracing import RequestTracingMiddleware, server_error


@asynccontextmanager
async def lifespan(app: FastAPI):
    get_auth_settings()  # Fail startup if the signing secret is missing or too short.
    port = os.getenv("METRICS_PORT")
    if not port:
        yield
        return
    # Only the monitoring stack enables this internal listener.
    server, thread = start_http_server(int(port))
    try:
        yield
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


app = FastAPI(title="CivicAssist API", version="0.1.0", lifespan=lifespan)
app.add_middleware(BodyLimitMiddleware)
app.middleware("http")(security_middleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[os.getenv("FRONTEND_URL", "http://localhost:3000")],
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "Authorization", "X-Request-ID"],
    expose_headers=["X-Request-ID"],
)
app.add_middleware(RequestTracingMiddleware)
app.add_exception_handler(Exception, server_error)
app.include_router(auth_router)
app.include_router(complaint_router)
app.include_router(admin_router)
app.include_router(operator_router)
app.include_router(community_router)
app.include_router(evidence_router)
app.include_router(knowledge_router)
app.include_router(evaluation_router)
app.include_router(responsibility_router)
app.include_router(intelligence_router)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # Validation errors must not echo submitted passwords or other request data.
    errors = [{key: error[key] for key in ("type", "loc", "msg")} for error in exc.errors()]
    return JSONResponse(status_code=422, content={"detail": errors})


@app.get("/api/v1/health", tags=["health"])
def health() -> dict[str, str]:
    """Report API process health."""
    return {"status": "ok"}


@app.get("/api/v1/ready", tags=["health"])
def ready() -> dict[str, str]:
    """Check required dependencies. Retrieval can fall back to keyword search."""
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1 FROM department_responsibilities LIMIT 0"))
        if not limit_store().ping():
            raise RuntimeError("Redis unavailable")
    except Exception as exc:
        raise HTTPException(503, "Service not ready") from exc
    return {"status": "ready"}
