import io
import wave
from uuid import UUID, uuid4

import pytest
from sqlalchemy import update
from sqlalchemy.exc import DBAPIError
from test_admin_status import account
from test_knowledge import seed_chunks

from app.community_models import AuditEvent
from app.intelligence import Analysis
from app.models import Complaint, Department, DepartmentOperator
from app.speech import decode_audio


@pytest.fixture
def case(auth_client):
    client, connection = auth_client
    owner, owner_id = account(client, connection, "owner@example.com")
    other, _ = account(client, connection, "other@example.com")
    admin, _ = account(client, connection, "admin@example.com", "administrator")
    draft = {
        "title": "Broken road surface",
        "description": "A pothole needs repair near the park.",
        "category": "roads",
        "location": "Test street",
        "latitude": 12.9716,
        "longitude": 77.5946,
    }
    receipt = client.post(
        "/api/v1/complaints", headers=owner, json={**draft, "submission_id": str(uuid4())}
    ).json()
    return client, connection, owner, owner_id, other, admin, draft, receipt["id"]


def test_assigned_lifecycle_requires_department_and_clears_consistently(case):
    client, connection, _, _, _, admin, _, identifier = case
    path = f"/api/v1/admin/complaints/{identifier}"
    assert (
        client.patch(
            path + "/status",
            headers=admin,
            json={
                "expected_status": "submitted",
                "status": "acknowledged",
                "note": "Reviewed report.",
            },
        ).status_code
        == 200
    )
    assert (
        client.patch(
            path + "/status",
            headers=admin,
            json={
                "expected_status": "acknowledged",
                "status": "assigned",
                "note": "Invalid without department.",
            },
        ).status_code
        == 409
    )
    department_id = uuid4()
    connection.execute(
        Department.__table__.insert().values(id=department_id, name="Roads", city="Test")
    )
    response = client.patch(
        path + "/department",
        headers=admin,
        json={"expected_department_id": None, "department_id": str(department_id)},
    )
    assert response.status_code == 200 and response.json()["status"] == "assigned"
    assert (
        client.patch(
            path + "/department",
            headers=admin,
            json={"expected_department_id": str(department_id), "department_id": None},
        ).json()["status"]
        == "acknowledged"
    )


def test_review_conflicts_and_private_information_requests(case):
    client, connection, owner, _, other, admin, _, identifier = case
    path = f"/api/v1/complaints/{identifier}/comments"
    assert (
        client.post(
            path, headers=owner, json={"text": "Where exactly?", "kind": "information_request"}
        ).status_code
        == 403
    )
    assert (
        client.post(
            path,
            headers=admin,
            json={"text": "Please add a landmark.", "kind": "information_request"},
        ).status_code
        == 201
    )
    assert (
        client.post(path, headers=owner, json={"text": "Near the park entrance."}).status_code
        == 201
    )
    assert client.get(path, headers=other).status_code == 404
    assert [row["author_role"] for row in client.get(path, headers=owner).json()] == [
        "administrator",
        "citizen",
    ]
    review = f"/api/v1/admin/complaints/{identifier}/review"
    data = {
        "expected_category": "roads",
        "expected_priority": None,
        "category": "roads",
        "priority": "high",
        "note": "Reviewed the citizen evidence.",
    }
    assert client.patch(review, headers=owner, json=data).status_code == 403
    assert client.patch(review, headers=admin, json=data).status_code == 200
    assert client.patch(review, headers=admin, json=data).status_code == 409
    with pytest.raises(DBAPIError), connection.begin_nested():
        connection.execute(update(AuditEvent).values(detail="tampered"))


def test_duplicate_suggestions_preserve_privacy_and_links_require_review(case, monkeypatch):
    client, _, owner, _, other, admin, draft, identifier = case
    monkeypatch.setattr("app.intelligence.embed", lambda texts: [[1.0, 0.0] for _ in texts])
    result = client.post("/api/v1/ai/detect-duplicates", headers=other, json=draft).json()
    assert result["items"][0]["id"] == identifier
    assert set(result["items"][0]) == {
        "id",
        "category",
        "status",
        "date",
        "similarity",
        "approximate_distance_m",
        "own",
        "explanation",
    }
    second = client.post(
        "/api/v1/complaints", headers=other, json={**draft, "submission_id": str(uuid4())}
    ).json()["id"]
    path = f"/api/v1/admin/complaints/{identifier}/duplicates"
    data = {"related_id": second, "note": "Human reviewed: same reported defect."}
    assert client.post(path, headers=owner, json=data).status_code == 403
    assert client.post(path, headers=admin, json=data).status_code == 200
    assert client.post(path, headers=admin, json=data).status_code == 200
    assert len(client.get(f"/api/v1/complaints/{identifier}/duplicates", headers=owner).json()) == 1
    assert client.get(f"/api/v1/complaints/{identifier}", headers=other).status_code == 404


def test_operator_duplicate_scope_is_live(case, monkeypatch):
    client, connection, _, _, _, _, draft, identifier = case
    operator, operator_id = account(
        client, connection, "operator@example.com", "department_operator"
    )
    department_id = uuid4()
    connection.execute(
        Department.__table__.insert().values(id=department_id, name="Roads", city="Test")
    )
    connection.execute(
        DepartmentOperator.__table__.insert().values(
            user_id=operator_id, department_id=department_id
        )
    )
    monkeypatch.setattr("app.intelligence.embed", lambda texts: [[1.0, 0.0] for _ in texts])
    assert (
        client.post("/api/v1/ai/detect-duplicates", headers=operator, json=draft).json()["items"]
        == []
    )
    connection.execute(
        update(Complaint)
        .where(Complaint.id == UUID(identifier))
        .values(department_id=department_id)
    )
    assert (
        len(
            client.post("/api/v1/ai/detect-duplicates", headers=operator, json=draft).json()[
                "items"
            ]
        )
        == 1
    )
    connection.execute(update(Department).values(is_active=False))
    assert (
        client.post("/api/v1/ai/detect-duplicates", headers=operator, json=draft).json()["items"]
        == []
    )


def test_analysis_is_configurable_owned_and_bound_to_the_reviewed_draft(case, monkeypatch):
    client, _, owner, _, other, _, draft, _ = case
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert client.get("/api/v1/ai/config", headers=owner).json()["generation"] is False
    assert client.post("/api/v1/ai/classify", headers=owner, json=draft).status_code == 503
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setattr("app.intelligence.retrieve", lambda *a, **kw: ([], []))
    monkeypatch.setattr(
        "app.intelligence.generate_structured",
        lambda *a, **kw: Analysis(
            category="roads",
            keywords=["pothole"],
            suggested_priority="normal",
            observations="Reported defect.",
            uncertainty="Requires staff review.",
        ),
    )
    result = client.post("/api/v1/ai/classify", headers=owner, json=draft)
    assert result.status_code == 200
    data = {**draft, "analysis_id": result.json()["analysis_id"], "submission_id": str(uuid4())}
    assert client.post("/api/v1/complaints", headers=other, json=data).status_code == 404
    assert (
        client.post(
            "/api/v1/complaints", headers=owner, json={**data, "title": "Changed report title"}
        ).status_code
        == 409
    )
    saved = client.post("/api/v1/complaints", headers=owner, json=data)
    assert saved.status_code == 201
    detail = client.get(f"/api/v1/complaints/{saved.json()['id']}", headers=owner).json()
    assert detail["analysis"]["suggested_priority"] == "normal"
    assert detail["approved_priority"] is None


def test_evaluations_save_real_labels_and_unavailable_modes(case, monkeypatch):
    client, connection, owner, _, _, admin, _, _ = case
    _, chunk_id = seed_chunks(connection)
    monkeypatch.setattr(
        "app.rag.retrieval.retrieve", lambda *a, **kw: ([{"id": str(chunk_id)}], [])
    )
    data = {
        "cases": [{"question": "Road repair procedure?", "relevant_ids": [str(chunk_id)]}],
        "k": 1,
    }
    assert client.post("/api/v1/knowledge/evaluate", headers=owner, json=data).status_code == 403
    result = client.post("/api/v1/knowledge/evaluate", headers=admin, json=data)
    assert result.status_code == 200 and result.json()["retrieval"]["bm25"]["metrics"]["mrr"] == 1
    assert result.json()["generation_metrics"]["faithfulness"] is None
    assert (
        client.get("/api/v1/knowledge/evaluations", headers=admin).json()[0]["id"]
        == result.json()["run_id"]
    )


def test_audio_decoding_rejects_invalid_and_oversized_inputs():
    pytest.importorskip("av")
    with pytest.raises(ValueError, match="supported audio"):
        decode_audio(b"not audio")
    with pytest.raises(ValueError, match="20 MB"):
        decode_audio(bytes(20 * 1024 * 1024 + 1))
    audio = io.BytesIO()
    with wave.open(audio, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        writer.writeframes(bytes(16000 * 2))
    assert len(decode_audio(audio.getvalue())) > 15000


def test_reviewed_answers_use_only_scored_items(case, monkeypatch):
    client, connection, _, _, _, admin, _, _ = case
    _, chunk_id = seed_chunks(connection)
    monkeypatch.setattr("app.evaluation.compare_retrieval", lambda *a: {})
    review = {
        "answer": "A reviewed test answer with one unsupported claim.",
        "relevant": True,
        "supported_claims": [True, False],
        "citations": {str(chunk_id): False},
    }
    base = {"question": "Which authority?", "relevant_ids": [str(chunk_id)]}
    data = {"cases": [{**base, "review": review}, {**base, "question": "Which area?"}]}
    path = "/api/v1/knowledge/evaluate"
    result = client.post(path, headers=admin, json=data).json()
    assert result["review_counts"] == {"answers": 1, "claims": 2, "citations": 1}
    assert result["generation_metrics"] == {
        "answer_relevance": 1,
        "faithfulness": 0.5,
        "citation_accuracy": 0,
    }
    review["citations"] = {str(uuid4()): True}
    assert client.post(path, headers=admin, json=data).status_code == 422
    review["citations"] = {}
    review["supported_claims"] = ["yes"]
    assert client.post(path, headers=admin, json=data).status_code == 422


def test_reference_requires_matching_passage_and_active_document(case, monkeypatch, tmp_path):
    import hashlib
    import json

    from app.knowledge_models import Document, DocumentChunk

    client, connection, owner, *_ = case
    document_id, chunk_id = seed_chunks(connection)
    path = "/api/v1/departments/responsibilities?category=roads"
    source = {
        "source_url": "https://example.gov.in/test",
        "city": "Example",
        "start": "Pothole",
        "end": "repair",
        "sha256": hashlib.sha256(b"Pothole reports and road repair").hexdigest(),
        "services": [{"categories": ["roads"], "name": "Example", "scope": "Test only"}],
    }
    monkeypatch.setattr(
        "app.responsibilities.__file__", str(tmp_path / "app" / "responsibilities.py")
    )
    (tmp_path / "service_references.json").write_text(json.dumps([source]))
    assert client.get(path, headers=owner).json()[0]["reference_only"] is True
    connection.execute(update(Document).where(Document.id == document_id).values(is_active=False))
    assert client.get(path, headers=owner).json() == []
    connection.execute(update(Document).where(Document.id == document_id).values(is_active=True))
    connection.execute(
        update(DocumentChunk)
        .where(DocumentChunk.id == chunk_id)
        .values(text="Pothole reports do not cover road repair")
    )
    assert client.get(path, headers=owner).json() == []


def test_responsibilities_require_current_reviewed_evidence_and_city(case, monkeypatch):
    from app.knowledge_models import Document

    client, connection, owner, _, _, admin, draft, _ = case
    document_id, chunk_id = seed_chunks(connection)
    key = str(chunk_id)
    department = client.post(
        "/api/v1/admin/departments", headers=admin, json={"name": "Roads", "city": "Test City"}
    ).json()
    dept = department["id"]
    path = f"/api/v1/admin/departments/{dept}/responsibilities"
    directory = "/api/v1/departments/responsibilities?category=roads"
    data = {
        "category": "roads",
        "chunk_id": key,
        "expected_revision": None,
        "scope": "Municipal road repairs",
    }
    assert client.post(path, headers=owner, json=data).status_code == 403
    assert (
        client.post(path, headers=admin, json={**data, "chunk_id": str(uuid4())}).status_code == 422
    )
    revision = client.post(path, headers=admin, json=data).json()["revision"]
    assert client.post(path, headers=admin, json=data).status_code == 409
    assert client.get(directory, headers=owner).json()[0]["chunk_id"] == key
    monkeypatch.setenv("GEMINI_API_KEY", "test-only")
    monkeypatch.setattr("app.intelligence.retrieve", lambda *a, **kw: ([{"id": key}], []))
    analysis = Analysis(
        category="roads",
        keywords=[],
        suggested_priority="normal",
        observations="Damage",
        uncertainty="Confirm ownership",
        department_id=dept,
        citation_ids=[key],
    )
    monkeypatch.setattr("app.intelligence.generate_structured", lambda *a: analysis)

    def classify(location):
        return client.post(
            "/api/v1/ai/classify", headers=owner, json={**draft, "location": location}
        )

    assert classify("West Test Cityville").status_code == 503
    assert classify("Park, Test City").json()["recommended_department"]["id"] == dept
    analysis.category = "garbage"
    assert classify("Park, Test City").status_code == 503
    connection.execute(update(Document).where(Document.id == document_id).values(current_version=3))
    assert client.get(directory, headers=owner).json() == []
    assert client.get(path, headers=admin).json()[0]["current"] is False
    assert client.delete(f"{path}/roads?revision={revision}", headers=admin).status_code == 204


def test_full_department_resolution_evidence_and_feedback_workflow(case, monkeypatch, tmp_path):
    from PIL import Image

    client, connection, owner, _, _, admin, _, identifier = case
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    operator, _ = account(client, connection, "operator@example.com")
    department = client.post(
        "/api/v1/admin/departments", headers=admin, json={"name": "Test Roads", "city": "Test City"}
    ).json()
    assert (
        client.post(
            f"/api/v1/admin/departments/{department['id']}/operators",
            headers=admin,
            json={"email": "operator@example.com"},
        ).status_code
        == 201
    )
    admin_path = f"/api/v1/admin/complaints/{identifier}"
    assert (
        client.patch(
            admin_path + "/status",
            headers=admin,
            json={
                "expected_status": "submitted",
                "status": "acknowledged",
                "note": "Citizen report reviewed.",
            },
        ).status_code
        == 200
    )
    assert (
        client.patch(
            admin_path + "/department",
            headers=admin,
            json={"expected_department_id": None, "department_id": department["id"]},
        ).json()["status"]
        == "assigned"
    )
    operator_path = f"/api/v1/operator/complaints/{identifier}"
    assert client.get(operator_path, headers=operator).status_code == 200
    assert (
        client.patch(
            operator_path + "/status",
            headers=operator,
            json={
                "expected_status": "assigned",
                "status": "in_progress",
                "note": "Inspection underway.",
            },
        ).status_code
        == 200
    )
    image = io.BytesIO()
    Image.new("RGB", (20, 20), "green").save(image, format="PNG")
    attachment = f"/api/v1/complaints/{identifier}/attachments"
    saved = client.post(
        attachment + "?purpose=resolution",
        headers=operator,
        files={"file": ("resolution.png", image.getvalue(), "image/png")},
    )
    assert saved.status_code == 201
    assert client.get(attachment + "/" + saved.json()["id"], headers=owner).status_code == 200
    assert (
        client.patch(
            operator_path + "/status",
            headers=operator,
            json={
                "expected_status": "in_progress",
                "status": "resolved",
                "note": "Repair completed with photograph.",
            },
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/complaints/{identifier}/feedback",
            headers=owner,
            json={"rating": 5, "note": "Repair is visible."},
        ).status_code
        == 200
    )
    tracked = client.get(f"/api/v1/complaints/{identifier}", headers=owner).json()
    assert [row["to_status"] for row in tracked["history"]] == [
        "submitted",
        "acknowledged",
        "assigned",
        "in_progress",
        "resolved",
    ]
    analytics = client.get("/api/v1/dashboard", headers=admin).json()
    assert analytics["departments"][0]["resolved"] == 1
    assert analytics["departments"][0]["mean_first_resolution_hours"] >= 0
    assert len(client.get("/api/v1/notifications", headers=owner).json()) >= 5
