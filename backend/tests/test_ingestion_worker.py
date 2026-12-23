import json
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy.orm import Session
from test_knowledge import seed_chunks

from app.knowledge_models import Document
from app.rag import ingestion
from app.workers.celery_app import DEAD_LETTERS, ingest


@pytest.fixture
def job(migrated_database, monkeypatch):
    connection, _ = migrated_database
    doc_id, _ = seed_chunks(connection)
    claim = uuid4()
    with Session(connection) as session:
        doc = session.get(Document, doc_id)
        doc.job_id = claim
        doc.status = "queued"
        session.commit()
        monkeypatch.setattr(ingestion, "get_engine", lambda: connection)
        store = Mock()
        monkeypatch.setattr(ingest.backend, "client", store)
        yield (str(doc_id), str(claim), True), doc, store


@pytest.mark.parametrize("error, attempts", [(httpx.ReadTimeout, 4), (ValueError, 1)])
def test_terminal_failure_is_dead_lettered_once(job, monkeypatch, error, attempts):
    args, doc, store = job
    download = Mock(side_effect=error("private source details"))
    monkeypatch.setattr(ingestion, "download", download)
    retry = Mock(wraps=ingest.retry)
    monkeypatch.setattr(ingest, "retry", retry)
    result = ingest.apply(args=args)
    assert result.failed() and download.call_count == attempts
    delays = [call.kwargs["countdown"] for call in retry.call_args_list]
    assert delays == ([5, 10, 20] if attempts == 4 else [])
    assert doc.status == "failed" and doc.current_version == 2
    store.rpush.assert_called_once()
    key, payload = store.rpush.call_args.args
    assert key == DEAD_LETTERS
    letter = json.loads(payload)
    assert (letter["document_id"], letter["job_id"], letter["force"]) == args
    assert letter["attempts"] == attempts and letter["error"] == error.__name__
    assert "private" not in payload + doc.error + str(result.result)
    assert ingest.apply(args=args).get() == "superseded"
    store.rpush.assert_called_once()


def test_partial_upload_retries_same_points_and_publishes_once(job, monkeypatch):
    args, doc, store = job
    vectors = Mock()
    vectors.upsert.side_effect = [httpx.ConnectError("offline"), None]
    monkeypatch.setattr(ingestion, "vector_client", lambda: vectors)
    monkeypatch.setattr(ingestion, "download", lambda url: (b"Test policy text. " * 5, "text/html"))
    monkeypatch.setattr(ingestion, "embed", lambda texts: [[1.0] for _ in texts])
    assert ingest.apply(args=args).get() == "ready"
    first, second = vectors.upsert.call_args_list
    assert first.kwargs["points"] == second.kwargs["points"]
    assert doc.status == "ready" and doc.current_version == 3
    store.rpush.assert_not_called()


def test_newer_claim_supersedes_failing_job(job, monkeypatch):
    args, doc, store = job

    def replace_job(url):
        with Session(ingestion.get_engine()) as session:
            row = session.get(Document, doc.id)
            row.job_id, row.status = uuid4(), "queued"
            session.commit()
        raise TimeoutError()

    monkeypatch.setattr(ingestion, "download", replace_job)
    assert ingest.apply(args=args).get() == "superseded"
    store.rpush.assert_not_called()
