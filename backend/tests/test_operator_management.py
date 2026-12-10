import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

import pytest
from fastapi import Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from test_admin_status import account

from app.admin import OperatorInput, add_department_operator, remove_department_operator
from app.models import Complaint, Department, DepartmentOperator, User


@pytest.fixture
def membership_case(auth_client):
    client, connection = auth_client
    admin, admin_id = account(client, connection, "admin@example.com", "administrator")
    citizen, citizen_id = account(client, connection, "candidate@example.com")
    departments = [uuid4(), uuid4()]
    for department_id in departments:
        connection.execute(
            Department.__table__.insert().values(
                id=department_id,
                name=str(department_id),
                city="Test City",
            )
        )
    return client, connection, admin, admin_id, citizen, citizen_id, departments


def test_add_remove_and_last_membership_restore_role_and_access(membership_case):
    client, connection, admin, _, candidate, candidate_id, departments = membership_case
    report = client.post(
        "/api/v1/complaints",
        headers=candidate,
        json={
            "submission_id": str(uuid4()),
            "title": "Operator access test report",
            "description": "A complaint assigned to the candidate's future department.",
            "category": "roads",
            "location": "Test street",
        },
    ).json()
    connection.execute(update(Complaint).values(department_id=departments[0]))
    base = f"/api/v1/admin/departments/{departments[0]}/operators"
    response = client.post(base, headers=admin, json={"email": " CANDIDATE@EXAMPLE.COM "})
    assert response.status_code == 201 and response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "id": str(candidate_id),
        "email": "candidate@example.com",
        "full_name": "Test User",
        "role_name": "department_operator",
    }
    assert (
        client.post(base, headers=admin, json={"email": "candidate@example.com"}).status_code == 200
    )
    assert connection.scalar(select(func.count()).select_from(DepartmentOperator)) == 1
    assert client.get("/api/v1/operator/complaints", headers=candidate).json()["total"] == 1
    assert client.get("/api/v1/complaints", headers=candidate).status_code == 403
    second = f"/api/v1/admin/departments/{departments[1]}/operators"
    assert (
        client.post(second, headers=admin, json={"email": "candidate@example.com"}).status_code
        == 201
    )
    response = client.delete(f"{base}/{candidate_id}", headers=admin)
    assert response.status_code == 204 and response.content == b""
    assert response.headers["cache-control"] == "no-store"
    assert (
        connection.scalar(select(User.role_name).where(User.id == candidate_id))
        == "department_operator"
    )
    assert client.get("/api/v1/operator/complaints", headers=candidate).json()["total"] == 0
    assert (
        client.patch(
            f"/api/v1/operator/complaints/{report['id']}/status",
            headers=candidate,
            json={
                "expected_status": "submitted",
                "status": "acknowledged",
                "note": "No longer assigned.",
            },
        ).status_code
        == 404
    )
    assert client.delete(f"{second}/{candidate_id}", headers=admin).status_code == 204
    assert connection.scalar(select(User.role_name).where(User.id == candidate_id)) == "citizen"
    assert client.get("/api/v1/operator/complaints", headers=candidate).status_code == 403
    assert client.get(f"/api/v1/complaints/{report['id']}", headers=candidate).status_code == 200
    assert client.delete(f"{second}/{candidate_id}", headers=admin).status_code == 204
    assert connection.scalar(select(func.count()).select_from(User)) == 2


def test_operator_listing_is_scoped_paginated_and_inactive_removal_is_allowed(membership_case):
    client, connection, admin, _, _, candidate_id, departments = membership_case
    base = f"/api/v1/admin/departments/{departments[0]}/operators"
    client.post(base, headers=admin, json={"email": "candidate@example.com"})
    _, second_id = account(client, connection, "z@example.com", "department_operator")
    connection.execute(
        DepartmentOperator.__table__.insert().values(
            user_id=second_id,
            department_id=departments[0],
        )
    )
    for offset, expected in [(0, [str(candidate_id)]), (1, [str(second_id)]), (2, [])]:
        response = client.get(f"{base}?limit=1&offset={offset}", headers=admin)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert response.json()["total"] == 2
        assert [item["id"] for item in response.json()["items"]] == expected
        assert all(
            set(item) == {"id", "email", "full_name", "role_name"}
            for item in response.json()["items"]
        )
    assert (
        client.get(f"/api/v1/admin/departments/{departments[1]}/operators", headers=admin).json()[
            "total"
        ]
        == 0
    )
    for query in ["limit=0", "limit=51", "offset=-1", "offset=100001"]:
        assert client.get(f"{base}?{query}", headers=admin).status_code == 422
    connection.execute(
        update(Department).where(Department.id == departments[0]).values(is_active=False)
    )
    assert client.get(base, headers=admin).json()["total"] == 2
    assert (
        client.post(base, headers=admin, json={"email": "candidate@example.com"}).status_code == 409
    )
    assert client.delete(f"{base}/{candidate_id}", headers=admin).status_code == 204
    assert client.get(base, headers=admin).json()["total"] == 1


def test_operator_management_rejects_missing_accounts_and_protects_administrators(membership_case):
    client, connection, admin, admin_id, _, candidate_id, departments = membership_case
    base = f"/api/v1/admin/departments/{departments[0]}/operators"
    for body, status in [
        ({"email": "unknown@example.com"}, 404),
        ({"email": "admin@example.com"}, 409),
        ({"email": "invalid"}, 422),
        ({"email": "candidate@example.com", "role_name": "administrator"}, 422),
        ({"email": "candidate@example.com", "user_id": str(admin_id)}, 422),
    ]:
        assert client.post(base, headers=admin, json=body).status_code == status
    missing = f"/api/v1/admin/departments/{uuid4()}/operators"
    assert client.get(missing, headers=admin).status_code == 404
    assert (
        client.post(missing, headers=admin, json={"email": "candidate@example.com"}).status_code
        == 404
    )
    assert client.delete(f"{missing}/{candidate_id}", headers=admin).status_code == 404
    assert client.delete(f"{base}/{uuid4()}", headers=admin).status_code == 404
    assert connection.scalar(select(func.count()).select_from(DepartmentOperator)) == 0
    assert connection.scalar(select(User.role_name).where(User.id == admin_id)) == "administrator"
    assert connection.scalar(select(User.role_name).where(User.id == candidate_id)) == "citizen"
    preflight = client.options(
        f"{base}/{candidate_id}",
        headers={
            "Origin": os.getenv("FRONTEND_URL", "http://localhost:3000"),
            "Access-Control-Request-Method": "DELETE",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert (
        preflight.status_code == 200
        and "DELETE" in preflight.headers["access-control-allow-methods"]
    )


@pytest.mark.parametrize("role", [None, "citizen", "department_operator"])
def test_operator_management_is_administrator_only(membership_case, role):
    client, connection, admin, admin_id, _, candidate_id, departments = membership_case
    _, other_id = account(client, connection, "other@example.com")
    connection.execute(
        DepartmentOperator.__table__.insert().values(
            user_id=candidate_id, department_id=departments[0]
        )
    )
    if role:
        connection.execute(update(User).where(User.id == admin_id).values(role_name=role))
    headers = admin if role else {}
    base = f"/api/v1/admin/departments/{departments[0]}/operators"
    expected = 403 if role else 401
    assert client.get(base, headers=headers).status_code == expected
    assert (
        client.post(base, headers=headers, json={"email": "other@example.com"}).status_code
        == expected
    )
    assert client.delete(f"{base}/{candidate_id}", headers=headers).status_code == expected
    assert connection.scalar(select(func.count()).select_from(DepartmentOperator)) == 1
    assert connection.scalar(select(User.role_name).where(User.id == other_id)) == "citizen"


def test_legacy_memberships_cannot_be_silently_activated_by_role_change(membership_case):
    client, connection, admin, _, _, candidate_id, departments = membership_case
    connection.execute(
        DepartmentOperator.__table__.insert().values(
            user_id=candidate_id, department_id=departments[1]
        )
    )
    assert (
        client.post(
            f"/api/v1/admin/departments/{departments[0]}/operators",
            headers=admin,
            json={"email": "candidate@example.com"},
        ).status_code
        == 409
    )
    assert connection.scalar(select(User.role_name).where(User.id == candidate_id)) == "citizen"
    assert (
        client.delete(
            f"/api/v1/admin/departments/{departments[1]}/operators/{candidate_id}", headers=admin
        ).status_code
        == 204
    )
    assert (
        client.post(
            f"/api/v1/admin/departments/{departments[0]}/operators",
            headers=admin,
            json={"email": "candidate@example.com"},
        ).status_code
        == 201
    )


def test_concurrent_membership_requests_are_serialized_per_account(committed_database):
    with Session(committed_database) as session:
        target = User(email="race@example.com", full_name="Candidate", password_hash="unused")
        departments = [Department(name=name, city="Test City") for name in ["First", "Second"]]
        session.add_all([target, *departments])
        session.commit()
        target_id, ids = target.id, [item.id for item in departments]

    def run_pair(action):
        barrier = Barrier(2)

        def run(department_id):
            with Session(committed_database) as session:
                barrier.wait(timeout=10)
                action(session, department_id)

        with ThreadPoolExecutor(max_workers=2) as executor:
            list(executor.map(run, ids))

    def add(session, department_id):
        add_department_operator(
            department_id, OperatorInput(email="race@example.com"), session, Response(), None
        )

    run_pair(add)
    with Session(committed_database) as session:
        assert session.scalar(select(func.count()).select_from(DepartmentOperator)) == 2
        assert session.get(User, target_id).role_name == "department_operator"

    def remove(session, department_id):
        remove_department_operator(department_id, target_id, session, Response(), None)

    run_pair(remove)
    with Session(committed_database) as session:
        assert session.scalar(select(func.count()).select_from(DepartmentOperator)) == 0
        assert session.get(User, target_id).role_name == "citizen"
