from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.auth import Database, get_current_user
from app.complaint_status import change_status
from app.complaints import (
    ComplaintPage,
    DepartmentOutput,
    StaffComplaintDetail,
    StatusUpdate,
    staff_detail,
)
from app.models import Complaint, ComplaintStatus, Department, User

router = APIRouter(prefix="/api/v1/admin", tags=["administration"])


def require_admin(user: Annotated[User, Depends(get_current_user)]) -> User:
    if user.role_name != "administrator":
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


Administrator = Annotated[User, Depends(require_admin)]


class DepartmentAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_department_id: UUID | None
    department_id: UUID | None


class DepartmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=160)
    city: str = Field(min_length=1, max_length=100)
    is_active: StrictBool = True


class DepartmentState(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    name: str = Field(min_length=1, max_length=160)
    city: str = Field(min_length=1, max_length=100)
    is_active: StrictBool


class DepartmentUpdate(DepartmentInput):
    is_active: StrictBool
    expected: DepartmentState


class ManagedDepartment(DepartmentOutput):
    is_active: bool


def save_department(session: Database, department: Department):
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if exc.orig.diag.constraint_name == "uq_departments_city_name":
            raise HTTPException(
                status_code=409, detail="Department name and city already exist"
            ) from exc
        raise
    session.refresh(department)
    return department


@router.get("/departments", response_model=list[ManagedDepartment])
def list_departments(
    session: Database,
    response: Response,
    user: Administrator,
    include_inactive: bool = False,
):
    response.headers["Cache-Control"] = "no-store"
    return session.scalars(
        select(Department)
        .where(True if include_inactive else Department.is_active.is_(True))
        .order_by(Department.city, Department.name, Department.id)
    ).all()


@router.post("/departments", status_code=201, response_model=ManagedDepartment)
def create_department(
    data: DepartmentInput,
    session: Database,
    response: Response,
    user: Administrator,
):
    response.headers["Cache-Control"] = "no-store"
    department = Department(**data.model_dump())
    session.add(department)
    return save_department(session, department)


@router.patch("/departments/{department_id}", response_model=ManagedDepartment)
def update_department(
    department_id: UUID,
    data: DepartmentUpdate,
    session: Database,
    response: Response,
    user: Administrator,
):
    response.headers["Cache-Control"] = "no-store"
    department = session.get(
        Department, department_id, with_for_update=True, populate_existing=True
    )
    if department is None:
        raise HTTPException(status_code=404, detail="Department not found")
    if DepartmentState.model_validate(department) != data.expected:
        raise HTTPException(status_code=409, detail="Department changed; refresh and review")
    for key, value in data.model_dump(exclude={"expected"}).items():
        setattr(department, key, value)
    return save_department(session, department)


@router.get("/complaints", response_model=ComplaintPage)
def list_complaints(
    session: Database,
    response: Response,
    user: Administrator,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    response.headers["Cache-Control"] = "no-store"
    return {
        "items": session.scalars(
            select(Complaint)
            .order_by(Complaint.created_at.desc(), Complaint.id.desc())
            .limit(limit)
            .offset(offset)
        ).all(),
        "total": session.scalar(select(func.count()).select_from(Complaint)),
        "limit": limit,
        "offset": offset,
    }


@router.get("/complaints/{complaint_id}", response_model=StaffComplaintDetail)
def get_complaint(complaint_id: UUID, session: Database, response: Response, user: Administrator):
    response.headers["Cache-Control"] = "no-store"
    complaint = session.get(Complaint, complaint_id)
    if complaint is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    return staff_detail(session, complaint)


@router.patch("/complaints/{complaint_id}/status", response_model=StaffComplaintDetail)
def update_status(
    complaint_id: UUID,
    data: StatusUpdate,
    session: Database,
    response: Response,
    user: Administrator,
):
    response.headers["Cache-Control"] = "no-store"
    complaint = change_status(
        session, complaint_id, user.id, data.expected_status, data.status, data.note
    )
    return staff_detail(session, complaint)


@router.patch("/complaints/{complaint_id}/department", response_model=StaffComplaintDetail)
def assign_department(
    complaint_id: UUID,
    data: DepartmentAssignment,
    session: Database,
    response: Response,
    user: Administrator,
):
    response.headers["Cache-Control"] = "no-store"
    complaint = session.get(Complaint, complaint_id, with_for_update=True, populate_existing=True)
    if complaint is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if complaint.status == ComplaintStatus.CLOSED:
        raise HTTPException(status_code=409, detail="Closed complaints cannot be reassigned")
    if complaint.department_id != data.expected_department_id:
        raise HTTPException(status_code=409, detail="Assignment changed; refresh and review")
    if data.department_id is not None:
        department = session.get(Department, data.department_id, with_for_update=True)
        if department is None or not department.is_active:
            raise HTTPException(status_code=422, detail="Choose an active department")
    complaint.department_id = data.department_id
    session.commit()
    session.refresh(complaint)
    return staff_detail(session, complaint)
