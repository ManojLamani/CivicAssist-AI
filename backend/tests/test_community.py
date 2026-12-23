import io
from uuid import UUID, uuid4

import pytest
from PIL import Image
from sqlalchemy import select, update
from test_admin_status import account

from app.community_models import AuditEvent, Notification
from app.models import Complaint


@pytest.fixture
def case(auth_client, monkeypatch, tmp_path):
    monkeypatch.setenv("STORAGE_ROOT", str(tmp_path))
    client, connection = auth_client
    owner, owner_id = account(client, connection, "owner@example.com")
    other, _ = account(client, connection, "other@example.com")
    data = {
        "submission_id": str(uuid4()),
        "title": "Private name and issue",
        "description": "Private description should never appear on the shared map.",
        "category": "roads",
        "location": "Private address",
        "latitude": 12.97163,
        "longitude": 77.59463,
    }
    receipt = client.post("/api/v1/complaints", headers=owner, json=data)
    assert receipt.status_code == 201
    return client, connection, owner, other, owner_id, receipt.json(), data


def test_coordinates_spatial_filter_and_map_privacy(case):
    client, _, owner, other, _, receipt, data = case
    rows = client.get("/api/v1/map/nearby?latitude=12.97&longitude=77.59", headers=other).json()
    assert len(rows) == 1 and rows[0]["latitude"] == 12.972
    assert set(rows[0]) == {"id", "category", "status", "latitude", "longitude", "date"}
    assert client.get("/api/v1/map/nearby?latitude=0&longitude=0", headers=owner).json() == []
    assert (
        client.get("/api/v1/map/nearby?latitude=91&longitude=0", headers=owner).status_code == 422
    )
    assert client.get(f"/api/v1/complaints/{receipt['id']}", headers=other).status_code == 404
    assert (
        client.post(
            "/api/v1/complaints",
            headers=owner,
            json=data | {"submission_id": str(uuid4()), "longitude": None},
        ).status_code
        == 422
    )


def test_notification_ownership_submission_retry_and_profile(case):
    client, connection, owner, other, owner_id, receipt, data = case
    assert client.post("/api/v1/complaints", headers=owner, json=data).status_code == 200
    notices = client.get("/api/v1/notifications", headers=owner).json()
    assert len(notices) == 1
    assert client.get("/api/v1/notifications", headers=other).json() == []
    path = f"/api/v1/notifications/{notices[0]['id']}/read"
    assert client.patch(path, headers=other).status_code == 404
    assert client.patch(path, headers=owner).status_code == 204
    assert connection.scalar(select(Notification.read_at)) is not None
    assert (
        client.patch(
            "/api/v1/profile",
            headers=owner,
            json={"full_name": "Updated Name", "role_name": "administrator"},
        ).status_code
        == 422
    )
    assert (
        client.patch("/api/v1/profile", headers=owner, json={"full_name": " Updated Name "}).json()[
            "full_name"
        ]
        == "Updated Name"
    )
    assert client.get("/api/v1/dashboard", headers=owner).json()["total"] == 1
    assert client.get("/api/v1/dashboard", headers=other).json()["total"] == 0
    assert connection.scalar(select(AuditEvent.actor_id)) == owner_id


def test_feedback_requires_owner_resolution_and_single_submission(case):
    client, connection, owner, other, _, receipt, _ = case
    path = f"/api/v1/complaints/{receipt['id']}/feedback"
    assert client.post(path, headers=owner, json={"rating": 5}).status_code == 409
    connection.execute(
        update(Complaint).where(Complaint.id == UUID(receipt["id"])).values(status="resolved")
    )
    assert client.post(path, headers=other, json={"rating": 5}).status_code == 404
    assert client.post(path, headers=owner, json={"rating": 6}).status_code == 422
    assert (
        client.post(path, headers=owner, json={"rating": 4, "note": "Fixed"}).json()["rating"] == 4
    )
    assert client.post(path, headers=owner, json={"rating": 3}).status_code == 409


def test_evidence_validates_bytes_and_enforces_private_access(case):
    client, _, owner, other, _, receipt, _ = case
    path = f"/api/v1/complaints/{receipt['id']}/attachments"
    assert (
        client.post(
            path + "?purpose=evidence",
            headers=owner,
            files={"file": ("x.jpg", b"fake image", "image/jpeg")},
        ).status_code
        == 422
    )
    assert (
        client.post(
            path + "?purpose=resolution",
            headers=owner,
            files={"file": ("x.jpg", b"fake image", "image/jpeg")},
        ).status_code
        == 403
    )
    image = io.BytesIO()
    Image.new("RGB", (20, 20), "red").save(image, format="PNG")
    response = client.post(
        path + "?purpose=evidence",
        headers=owner,
        files={"file": ("photo.png", image.getvalue(), "image/png")},
    )
    assert response.status_code == 201
    url = path + "/" + response.json()["id"]
    assert client.get(url, headers=other).status_code == 404
    stored = client.get(url, headers=owner)
    assert (
        stored.headers["content-type"] == "image/jpeg"
        and stored.headers["cache-control"] == "no-store"
    )
    assert len(client.get(path, headers=owner).json()) == 1
