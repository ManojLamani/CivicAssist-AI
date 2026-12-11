import os

from celery import Celery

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


@celery_app.task(name="civicassist.knowledge.ingest", soft_time_limit=600, time_limit=660)
def ingest(document_id, job_id, force=False):
    from app.rag.ingestion import ingest_document

    return ingest_document(document_id, job_id, force)
