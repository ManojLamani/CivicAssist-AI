from uuid import uuid4

import pytest
from sqlalchemy.orm import Session
from test_admin_status import account

from app.knowledge_models import Document, DocumentChunk, DocumentVersion
from app.rag.evaluation import retrieval_metrics
from app.rag.generation import GroundedAnswer, answer_question
from app.rag.ingestion import chunk_pages, extract_pages, validate_source
from app.rag.retrieval import corpus, reciprocal_rank_fusion, retrieve


def test_government_source_validation_and_page_preserving_chunks():
    assert validate_source("https://test.gov.in/policy.pdf") == "test.gov.in"
    for url in [
        "http://test.gov.in/x",
        "https://evil.com/x",
        "https://test.gov.in@127.0.0.1/x",
        "https://test.gov.in:8080/x",
    ]:
        with pytest.raises(ValueError):
            validate_source(url)
    chunks = chunk_pages([(4, "PROCEDURE\n" + "Public service procedure and evidence. " * 100)])
    assert len(chunks) > 1 and all(item["page"] == 4 for item in chunks)
    assert all(item["heading"] == "PROCEDURE" for item in chunks)
    pages = extract_pages(
        b"<html><nav>ignore</nav><h1>Heading</h1><p>Trusted document body.</p>"
        b"<script>ignore()</script></html>",
        "text/html",
    )
    assert pages[0][0] is None and "ignore" not in pages[0][1]


def test_retrieval_metrics_and_fusion_are_computed_from_gold_labels():
    assert reciprocal_rank_fusion([["a", "b"], ["b", "c"]])[0] == "b"
    metrics = retrieval_metrics(["irrelevant", "relevant"], ["relevant"], 2)
    assert metrics["precision_at_k"] == 0.5 and metrics["recall_at_k"] == 1
    assert metrics["mrr"] == 0.5 and 0 < metrics["ndcg"] < 1


@pytest.fixture
def knowledge_case(auth_client, monkeypatch):
    client, connection = auth_client
    admin, _ = account(client, connection, "admin@example.com", "administrator")
    owner, owner_id = account(client, connection, "reader@example.com")
    other, _ = account(client, connection, "other@example.com")
    monkeypatch.setattr("app.knowledge.celery_app.send_task", lambda *args, **kwargs: None)
    return client, connection, admin, owner, owner_id, other


def test_document_administration_queue_and_validation(knowledge_case, monkeypatch):
    client, _, admin, owner, _, _ = knowledge_case
    data = {
        "title": "Test document fixture",
        "source_url": "https://example.gov.in/policy.pdf",
        "publisher": "Test publisher",
        "category": "roads",
    }
    assert client.post("/api/v1/knowledge/documents", headers=owner, json=data).status_code == 403
    assert (
        client.post(
            "/api/v1/knowledge/documents",
            headers=admin,
            json=data | {"source_url": "https://evil.com"},
        ).status_code
        == 422
    )
    response = client.post("/api/v1/knowledge/documents", headers=admin, json=data)
    assert response.status_code == 201 and response.json()["status"] == "queued"
    assert client.post("/api/v1/knowledge/documents", headers=admin, json=data).status_code == 409
    identifier = response.json()["id"]
    assert (
        client.patch(
            f"/api/v1/knowledge/documents/{identifier}", headers=admin, json={"is_active": False}
        ).json()["is_active"]
        is False
    )

    def unavailable(*args, **kwargs):
        raise RuntimeError("test unavailable")

    monkeypatch.setattr("app.knowledge.celery_app.send_task", unavailable)
    assert (
        client.post(f"/api/v1/knowledge/documents/{identifier}/reindex", headers=admin).json()[
            "status"
        ]
        == "failed"
    )


def seed_chunks(connection):
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        document = Document(
            title="Test-only road fixture",
            source_url="https://example.gov.in/test",
            publisher="Test fixture",
            category="roads",
            current_version=2,
            status="ready",
        )
        session.add(document)
        session.flush()
        old = DocumentVersion(document_id=document.id, number=1, checksum="old")
        current = DocumentVersion(document_id=document.id, number=2, checksum="current")
        session.add_all([old, current])
        session.flush()
        session.add(
            DocumentChunk(
                version_id=old.id,
                sequence=0,
                page=1,
                heading="old",
                text="Old pothole fixture text.",
            )
        )
        chunk = DocumentChunk(
            version_id=current.id,
            sequence=0,
            page=2,
            heading="Road repair",
            text="Pothole reports and road repair fixture text for retrieval testing.",
        )
        session.add(chunk)
        session.commit()
        return document.id, chunk.id


def test_retrieval_filters_versions_categories_and_inactive_sources(knowledge_case):
    _, connection, _, _, _, _ = knowledge_case
    document_id, chunk_id = seed_chunks(connection)
    with Session(connection, join_transaction_mode="create_savepoint") as session:
        rows, _ = retrieve(session, "pothole road", mode="bm25")
        assert [row["id"] for row in rows] == [str(chunk_id)] and rows[0]["page"] == 2
        assert retrieve(session, "pothole", category="water", mode="bm25")[0] == []
        document = session.get(Document, document_id)
        document.is_active = False
        session.flush()
        assert corpus(session) == []


def test_assistant_conversations_are_private_and_missing_evidence_is_explicit(knowledge_case):
    client, _, _, owner, _, other = knowledge_case
    result = client.post(
        "/api/v1/assistant/chat", headers=owner, json={"question": "How can I report a pothole?"}
    )
    assert result.status_code == 200 and result.json()["mode"] == "insufficient_evidence"
    identifier = result.json()["conversation_id"]
    assert (
        len(client.get(f"/api/v1/assistant/conversations/{identifier}", headers=owner).json()) == 2
    )
    assert (
        client.get(f"/api/v1/assistant/conversations/{identifier}", headers=other).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/assistant/chat",
            headers=other,
            json={"question": "What next?", "conversation_id": identifier},
        ).status_code
        == 404
    )
    assert client.get("/api/v1/assistant/conversations", headers=other).json() == []


def test_generated_citations_cannot_invent_sources(knowledge_case, monkeypatch):
    _, connection, _, _, _, _ = knowledge_case
    seed_chunks(connection)
    with Session(connection) as session:
        records = corpus(session)
    monkeypatch.setenv("GEMINI_API_KEY", "test-only-not-a-real-key")
    monkeypatch.setattr(
        "app.rag.generation.generate_structured",
        lambda *args: GroundedAnswer(answer="Test answer", citation_ids=[str(uuid4())]),
    )
    with pytest.raises(ValueError):
        answer_question("Test question", records)
    monkeypatch.delenv("GEMINI_API_KEY")
    assert answer_question("Test question", records)["mode"] == "retrieved_passages"
