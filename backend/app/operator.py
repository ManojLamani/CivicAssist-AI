from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select

from app.auth import Database, get_current_user
from app.complaint_status import change_status, operator_departments
from app.complaints import ComplaintPage, StaffComplaintDetail, StatusUpdate, staff_detail
from app.models import Complaint, User

router = APIRouter(prefix="/api/v1/operator/complaints", tags=["department operations"])


def require_operator(user: Annotated[User, Depends(get_current_user)]) -> User:
    if user.role_name != "department_operator":
        raise HTTPException(status_code=403, detail="Department operator access required")
    return user


Operator = Annotated[User, Depends(require_operator)]


@router.get("", response_model=ComplaintPage)
def list_complaints(
    session: Database,
    response: Response,
    user: Operator,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    response.headers["Cache-Control"] = "no-store"
    assigned = Complaint.department_id.in_(operator_departments(user.id))
    return {
        "items": session.scalars(
            select(Complaint)
            .where(assigned)
            .order_by(Complaint.created_at.desc(), Complaint.id.desc())
            .limit(limit)
            .offset(offset)
        ).all(),
        "total": session.scalar(select(func.count()).select_from(Complaint).where(assigned)),
        "limit": limit,
        "offset": offset,
    }


@router.get("/{complaint_id}", response_model=StaffComplaintDetail)
def get_complaint(complaint_id: UUID, session: Database, response: Response, user: Operator):
    response.headers["Cache-Control"] = "no-store"
    complaint = session.scalar(
        select(Complaint).where(
            Complaint.id == complaint_id,
            Complaint.department_id.in_(operator_departments(user.id)),
        )
    )
    if complaint is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    return staff_detail(session, complaint)


@router.patch("/{complaint_id}/status", response_model=StaffComplaintDetail)
def update_status(
    complaint_id: UUID,
    data: StatusUpdate,
    session: Database,
    response: Response,
    user: Operator,
):
    response.headers["Cache-Control"] = "no-store"
    complaint = change_status(
        session,
        complaint_id,
        user.id,
        data.expected_status,
        data.status,
        data.note,
        operator_id=user.id,
    )
    return staff_detail(session, complaint)
