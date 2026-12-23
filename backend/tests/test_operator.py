from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import delete, event, func, select, update
from sqlalchemy.orm import Session
from test_admin_status import account

from app.complaint_status import change_status, record_status
from app.models import (
    Complaint,
    ComplaintStatus,
    ComplaintStatusHistory,
    Department,
    DepartmentOperator,
    User,
)


@pytest.fixture
def operator_case(auth_client):
    client, connection = auth_client
    citizen, _ = account(client, connection, "owner@example.com")
    operator, operator_id = account(
        client, connection, "operator@example.com", "department_operator"
    )
    departments = [uuid4() for _ in range(4)]
    for index, department_id in enumerate(departments):
        connection.execute(
            Department.__table__.insert().values(
                id=department_id,
                name=f"Department {index}",
                city="Test City",
                is_active=index != 3,
            )
        )
        if index != 2:
            connection.execute(
                DepartmentOperator.__table__.insert().values(
                    user_id=operator_id,
                    department_id=department_id,
                )
            )
    reports = []
    for department_id in [*departments, None]:
        response = client.post(
            "/api/v1/complaints",
            headers=citizen,
            json={
                "submission_id": str(uuid4()),
                "title": "Operator scope test report",
                "description": "A saved report for testing department access.",
                "category": "roads",
                "location": "Local test street",
            },
        )
        assert response.status_code == 201
        report = response.json()
        connection.execute(
            update(Complaint)
            .where(Complaint.id == UUID(report["id"]))
            .values(
                department_id=department_id,
            )
        )
        reports.append(report)
    return client, connection, operator, operator_id, citizen, departments, reports


def test_operator_queue_is_paginated_and_scoped_to_all_active_memberships(operator_case):
    client, _, operator, _, _, _, reports = operator_case
    expected = sorted([item["id"] for item in reports[:2]], reverse=True)
    for offset in [0, 1, 2]:
        response = client.get(
            f"/api/v1/operator/complaints?limit=1&offset={offset}", headers=operator
        )
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        page = response.json()
        assert page["total"] == 2 and page["limit"] == 1 and page["offset"] == offset
        assert [item["id"] for item in page["items"]] == expected[offset : offset + 1]
        assert all("description" not in item and "location" not in item for item in page["items"])
    for query in ["limit=0", "limit=51", "offset=-1", "offset=100001"]:
        assert (
            client.get(f"/api/v1/operator/complaints?{query}", headers=operator).status_code == 422
        )


def test_operator_status_updates_reuse_history_and_citizen_tracking(operator_case):
    client, connection, operator, operator_id, citizen, _, reports = operator_case
    report_id = reports[0]["id"]
    path = f"/api/v1/operator/complaints/{report_id}"
    detail = client.get(path, headers=operator)
    assert detail.status_code == 200 and detail.json()["allowed_statuses"] == ["acknowledged"]
    assert detail.headers["cache-control"] == "no-store"
    previous = "submitted"
    for target in ["acknowledged", "in_progress", "resolved"]:
        response = client.patch(
            path + "/status",
            headers=operator,
            json={
                "expected_status": previous,
                "status": target,
                "note": f"Department update: {target}.",
            },
        )
        assert response.status_code == 200 and response.json()["status"] == target
        assert response.headers["cache-control"] == "no-store"
        previous = target
    events = connection.execute(
        select(ComplaintStatusHistory.__table__)
        .where(ComplaintStatusHistory.complaint_id == UUID(report_id))
        .order_by(ComplaintStatusHistory.id)
    ).all()
    assert len(events) == 4 and all(item.actor_id == operator_id for item in events[1:])
    tracked = client.get(f"/api/v1/complaints/{report_id}", headers=citizen).json()
    assert tracked["status"] == "resolved" and len(tracked["history"]) == 4
    assert tracked["history"][-1]["note"] == "Department update: resolved."
    assert "actor_id" not in tracked["history"][-1]
    assert client.get("/api/v1/admin/complaints", headers=operator).status_code == 403
    assert (
        client.patch(
            f"/api/v1/admin/complaints/{report_id}/department",
            headers=operator,
            json={"expected_department_id": None, "department_id": None},
        ).status_code
        == 403
    )


def test_outside_inactive_unassigned_and_unknown_complaints_all_return_404(operator_case):
    client, connection, operator, _, _, _, reports = operator_case
    for report_id in [*[item["id"] for item in reports[2:]], str(uuid4())]:
        path = f"/api/v1/operator/complaints/{report_id}"
        for response in [
            client.get(path, headers=operator),
            client.patch(
                path + "/status",
                headers=operator,
                json={
                    "expected_status": "submitted",
                    "status": "acknowledged",
                    "note": "Reviewed.",
                },
            ),
        ]:
            assert response.status_code == 404 and response.json() == {
                "detail": "Complaint not found"
            }
    assert connection.scalar(select(func.count()).select_from(ComplaintStatusHistory)) == 5


@pytest.mark.parametrize("change", ["membership", "inactive", "reassigned"])
def test_operator_access_is_rechecked_after_scope_changes(operator_case, change):
    client, connection, operator, operator_id, _, departments, reports = operator_case
    path = f"/api/v1/operator/complaints/{reports[0]['id']}"
    assert client.get(path, headers=operator).status_code == 200
    if change == "membership":
        connection.execute(
            delete(DepartmentOperator).where(DepartmentOperator.user_id == operator_id)
        )
    elif change == "inactive":
        connection.execute(
            update(Department).where(Department.id == departments[0]).values(is_active=False)
        )
    else:
        connection.execute(
            update(Complaint)
            .where(Complaint.id == UUID(reports[0]["id"]))
            .values(
                department_id=departments[2],
            )
        )
    assert client.get(path, headers=operator).status_code == 404
    assert (
        client.patch(
            path + "/status",
            headers=operator,
            json={
                "expected_status": "submitted",
                "status": "acknowledged",
                "note": "Stale access.",
            },
        ).status_code
        == 404
    )
    listed = client.get("/api/v1/operator/complaints", headers=operator).json()
    assert reports[0]["id"] not in [item["id"] for item in listed["items"]]
    if change == "membership":
        assert listed["items"] == [] and listed["total"] == 0
    assert connection.scalar(select(func.count()).select_from(ComplaintStatusHistory)) == 5


@pytest.mark.parametrize("role", [None, "citizen", "administrator"])
def test_operator_routes_require_operator_role(operator_case, role):
    client, connection, operator, operator_id, _, _, reports = operator_case
    if role:
        connection.execute(update(User).where(User.id == operator_id).values(role_name=role))
    headers = operator if role else {}
    status = 403 if role else 401
    path = f"/api/v1/operator/complaints/{reports[0]['id']}"
    assert client.get("/api/v1/operator/complaints", headers=headers).status_code == status
    assert client.get(path, headers=headers).status_code == status
    assert (
        client.patch(
            path + "/status",
            headers=headers,
            json={
                "expected_status": "submitted",
                "status": "acknowledged",
                "note": "Reviewed.",
            },
        ).status_code
        == status
    )


def test_operator_updates_reject_stale_disallowed_and_spoofed_inputs(operator_case):
    client, connection, operator, _, _, _, reports = operator_case
    path = f"/api/v1/operator/complaints/{reports[0]['id']}/status"
    body = {"expected_status": "submitted", "status": "acknowledged", "note": "Reviewed."}
    for changes, status in [
        ({"expected_status": "acknowledged"}, 409),
        ({"status": "closed"}, 409),
        ({"note": " "}, 422),
        ({"note": "x" * 1001}, 422),
        ({"department_id": str(uuid4())}, 422),
        ({"actor_id": str(uuid4())}, 422),
    ]:
        assert client.patch(path, headers=operator, json=body | changes).status_code == status
    assert connection.scalar(select(func.count()).select_from(ComplaintStatusHistory)) == 5


def test_reassignment_while_operator_waits_for_lock_revokes_update(committed_database):
    with Session(committed_database) as session:
        actor = User(
            email="race-operator@example.com",
            full_name="Operator",
            password_hash="unused",
            role_name="department_operator",
        )
        departments = [Department(name=name, city="Test City") for name in ["First", "Second"]]
        session.add_all([actor, *departments])
        session.flush()
        session.add(DepartmentOperator(user_id=actor.id, department_id=departments[0].id))
        complaint = Complaint(
            user_id=actor.id,
            department_id=departments[0].id,
            submission_id=uuid4(),
            title="Reassignment race report",
            description="Verify scope after waiting for the complaint lock.",
            category="roads",
            location="Test street",
        )
        session.add(complaint)
        session.flush()
        record_status(session, complaint, actor.id, None, "Complaint submitted.")
        session.commit()
        complaint_id, actor_id, target_id = complaint.id, actor.id, departments[1].id
    attempted = Event()

    def update_as_operator():
        with Session(committed_database) as session:

            def before_execute(conn, cursor, statement, parameters, context, executemany):
                if "FOR UPDATE" in statement:
                    attempted.set()

            event.listen(session.connection(), "before_cursor_execute", before_execute)
            try:
                change_status(
                    session,
                    complaint_id,
                    actor_id,
                    ComplaintStatus.SUBMITTED,
                    ComplaintStatus.ACKNOWLEDGED,
                    "Stale department update.",
                    operator_id=actor_id,
                )
                return 200
            except HTTPException as exc:
                return exc.status_code

    with Session(committed_database) as admin, ThreadPoolExecutor(max_workers=1) as executor:
        complaint = admin.get(Complaint, complaint_id, with_for_update=True)
        future = executor.submit(update_as_operator)
        try:
            assert attempted.wait(timeout=10)
        finally:
            complaint.department_id = target_id
            admin.commit()
        assert future.result(timeout=10) == 404
    with Session(committed_database) as session:
        assert session.get(Complaint, complaint_id).status == "submitted"
        assert session.scalar(select(func.count()).select_from(ComplaintStatusHistory)) == 1
