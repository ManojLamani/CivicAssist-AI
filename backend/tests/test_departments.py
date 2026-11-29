from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select
from test_admin_status import account

from app.models import Complaint, Department, DepartmentOperator


@pytest.fixture
def department_admin(auth_client):
    client, connection = auth_client
    headers, _ = account(client, connection, "department-admin@example.com", "administrator")
    return client, connection, headers


def change(client, headers, original, **changes):
    expected = {key: original[key] for key in ["name", "city", "is_active"]}
    return client.patch(
        f"/api/v1/admin/departments/{original['id']}",
        headers=headers,
        json={**expected, **changes, "expected": expected},
    )


def test_create_edit_deactivate_and_reactivate_department(department_admin):
    client, connection, headers = department_admin
    response = client.post(
        "/api/v1/admin/departments",
        headers=headers,
        json={"name": " Roads ", "city": " Test City "},
    )
    assert response.status_code == 201 and response.headers["cache-control"] == "no-store"
    original = response.json()
    assert original["name"] == "Roads" and original["city"] == "Test City" and original["is_active"]
    response = change(client, headers, original, name="Public Works", city="Another City")
    assert response.status_code == 200
    edited = response.json()
    assert edited["id"] == original["id"] and edited["name"] == "Public Works"
    assert edited["city"] == "Another City"
    assert response.headers["cache-control"] == "no-store"
    response = change(client, headers, edited, is_active=False)
    assert response.status_code == 200 and not response.json()["is_active"]
    inactive = response.json()
    assert client.get("/api/v1/admin/departments", headers=headers).json() == []
    response = client.get("/api/v1/admin/departments?include_inactive=true", headers=headers)
    assert response.json() == [inactive] and response.headers["cache-control"] == "no-store"
    assert connection.scalar(select(func.count()).select_from(Department)) == 1
    assert change(client, headers, inactive, is_active=True).status_code == 200
    assert len(client.get("/api/v1/admin/departments", headers=headers).json()) == 1


def test_department_duplicates_and_stale_edits_do_not_overwrite(department_admin):
    client, connection, headers = department_admin
    original = client.post(
        "/api/v1/admin/departments", headers=headers, json={"name": "Roads", "city": "Test City"}
    ).json()
    assert (
        client.post(
            "/api/v1/admin/departments",
            headers=headers,
            json={"name": " Roads ", "city": " Test City "},
        ).status_code
        == 409
    )
    second = client.post(
        "/api/v1/admin/departments", headers=headers, json={"name": "Water", "city": "Test City"}
    ).json()
    assert change(client, headers, second, name="Roads").status_code == 409
    updated = change(client, headers, original, name="Public Works").json()
    assert change(client, headers, original, is_active=False).status_code == 409
    assert client.get("/api/v1/admin/departments", headers=headers).json() == [updated, second]
    assert connection.scalar(select(func.count()).select_from(Department)) == 2
    assert (
        client.patch(
            f"/api/v1/admin/departments/{uuid4()}",
            headers=headers,
            json={
                "name": "Missing",
                "city": "Test City",
                "is_active": True,
                "expected": {
                    "name": "Missing",
                    "city": "Test City",
                    "is_active": True,
                },
            },
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"name": " "},
        {"city": " "},
        {"name": "x" * 161},
        {"city": "x" * 101},
        {"is_active": "false"},
        {"id": str(uuid4())},
        {"role_name": "administrator"},
    ],
)
def test_invalid_department_writes_are_rejected(department_admin, changes):
    client, connection, headers = department_admin
    values = {"name": "Roads", "city": "Test City", "is_active": True}
    assert (
        client.post("/api/v1/admin/departments", headers=headers, json=values | changes).status_code
        == 422
    )
    original = client.post("/api/v1/admin/departments", headers=headers, json=values).json()
    assert change(client, headers, original, **changes).status_code == 422
    assert connection.scalar(select(Department.name)) == "Roads"
    assert (
        client.patch(
            f"/api/v1/admin/departments/{original['id']}", headers=headers, json=values
        ).status_code
        == 422
    )


@pytest.mark.parametrize("role", [None, "citizen", "department_operator"])
def test_department_management_requires_administrator(auth_client, role):
    client, connection = auth_client
    headers, _ = account(client, connection, "other@example.com", role or "citizen")
    headers = headers if role else {}
    expected = 403 if role else 401
    values = {"name": "Roads", "city": "Test City", "is_active": True}
    assert (
        client.get("/api/v1/admin/departments?include_inactive=true", headers=headers).status_code
        == expected
    )
    assert (
        client.post("/api/v1/admin/departments", headers=headers, json=values).status_code
        == expected
    )
    assert (
        client.patch(
            f"/api/v1/admin/departments/{uuid4()}",
            headers=headers,
            json=values | {"expected": values},
        ).status_code
        == expected
    )
    assert connection.scalar(select(Department.id)) is None


def test_deactivation_retains_assignments_and_controls_operator_access(auth_client):
    client, connection = auth_client
    admin, _ = account(client, connection, "admin@example.com", "administrator")
    citizen, _ = account(client, connection, "citizen@example.com")
    operator, operator_id = account(
        client, connection, "operator@example.com", "department_operator"
    )
    department = client.post(
        "/api/v1/admin/departments", headers=admin, json={"name": "Roads", "city": "Test City"}
    ).json()
    connection.execute(
        DepartmentOperator.__table__.insert().values(
            user_id=operator_id,
            department_id=UUID(department["id"]),
        )
    )
    receipt = client.post(
        "/api/v1/complaints",
        headers=citizen,
        json={
            "submission_id": str(uuid4()),
            "title": "Department activity test report",
            "description": "Verify assignments survive department deactivation.",
            "category": "roads",
            "location": "Test street",
        },
    ).json()
    assignment_path = f"/api/v1/admin/complaints/{receipt['id']}/department"
    assert (
        client.patch(
            assignment_path,
            headers=admin,
            json={
                "department_id": department["id"],
                "expected_department_id": None,
            },
        ).status_code
        == 200
    )
    assert client.get("/api/v1/operator/complaints", headers=operator).json()["total"] == 1
    inactive = change(client, admin, department, is_active=False).json()
    assert client.get("/api/v1/operator/complaints", headers=operator).json()["total"] == 0
    assert (
        client.patch(
            f"/api/v1/operator/complaints/{receipt['id']}/status",
            headers=operator,
            json={
                "expected_status": "submitted",
                "status": "acknowledged",
                "note": "Inactive department.",
            },
        ).status_code
        == 404
    )
    assert (
        client.patch(
            assignment_path,
            headers=admin,
            json={
                "department_id": department["id"],
                "expected_department_id": department["id"],
            },
        ).status_code
        == 422
    )
    tracked = client.get(f"/api/v1/complaints/{receipt['id']}", headers=citizen).json()
    assert tracked["department"]["id"] == department["id"] and tracked["status"] == "submitted"
    assert connection.scalar(select(Complaint.department_id)) == UUID(department["id"])
    assert change(client, admin, inactive, is_active=True).status_code == 200
    assert client.get("/api/v1/operator/complaints", headers=operator).json()["total"] == 1
    assert (
        client.delete(f"/api/v1/admin/departments/{department['id']}", headers=admin).status_code
        == 405
    )


def test_existing_department_whitespace_can_be_corrected(department_admin):
    client, connection, headers = department_admin
    connection.execute(Department.__table__.insert().values(name=" Roads ", city=" Test City "))
    original = client.get("/api/v1/admin/departments", headers=headers).json()[0]
    response = change(client, headers, original, name="Roads", city="Test City")
    assert response.status_code == 200 and response.json()["name"] == "Roads"
