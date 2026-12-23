import json
import os
import socket
from datetime import UTC, datetime

import httpx
from celery import Celery
from celery.exceptions import Reject, SoftTimeLimitExceeded
from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
from sqlalchemy.exc import OperationalError, SQLAlchemyError

DEAD_LETTERS = "civicassist:knowledge:dead"
redis_url = os.getenv("REDIS_URL", "redis://localhost:6379/0")
celery_app = Celery("civicassist", broker=redis_url, backend=redis_url)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    broker_connection_retry_on_startup=True,
)


@celery_app.task(name="civicassist.health.ping")
def ping() -> str:
    """Exercise the broker, worker, and result backend without creating product data."""
    return "pong"


def is_transient(exc):
    if isinstance(exc, ResponseHandlingException):
        exc = exc.source
    if isinstance(exc, (httpx.HTTPStatusError, UnexpectedResponse)):
        status = (
            exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else exc.status_code
        )
        return status in {408, 429} or (status is not None and 500 <= status < 600)
    return isinstance(
        exc,
        (
            httpx.TransportError,
            socket.gaierror,
            TimeoutError,
            SoftTimeLimitExceeded,
            OperationalError,
        ),
    )


@celery_app.task(
    bind=True,
    name="civicassist.knowledge.ingest",
    max_retries=3,
    soft_time_limit=600,
    time_limit=660,
)
def ingest(self, document_id, job_id, force=False):
    from app.rag.ingestion import ingest_document, record_failure

    try:
        return ingest_document(document_id, job_id, force)
    except Exception as exc:
        error = type(exc).__name__
        retry = self.request.retries < self.max_retries and is_transient(exc)

    try:
        if not record_failure(document_id, job_id, error, retry=retry):
            return "superseded"
        if retry:
            try:
                raise self.retry(exc=RuntimeError(error), countdown=5 * 2**self.request.retries)
            except Reject:
                error = "RetryPublishError"
                if not record_failure(document_id, job_id, error):
                    return "superseded"
    except SQLAlchemyError:
        # A database outage must not hide the failed job from operators.
        error = "FailureStateUnavailable"

    letter = {
        "document_id": str(document_id),
        "job_id": str(job_id),
        "force": force,
        "attempts": self.request.retries + 1,
        "error": error,
        "failed_at": datetime.now(UTC).isoformat(),
    }
    self.backend.client.rpush(DEAD_LETTERS, json.dumps(letter))
    raise RuntimeError(f"Ingestion failed ({error})")
