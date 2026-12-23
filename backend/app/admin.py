from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.auth import Database, UserOutput, get_current_user
from app.cache import invalidate_dashboard
from app.community_models import AuditEvent, Notification
from app.complaint_status import change_status, record_status
from app.complaints import (
    ComplaintPage,
    DepartmentOutput,
    StaffComplaintDetail,
    StatusUpdate,
    staff_detail,
)
from app.models import Complaint, ComplaintStatus, Department, DepartmentOperator, User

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


class OperatorInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: EmailStr = Field(max_length=320)


class OperatorPage(BaseModel):
    items: list[UserOutput]
    total: int
    limit: int
    offset: int


def save_department(session: Database, department: Department, actor_id: UUID):
    try:
        session.flush()
        session.add(
            AuditEvent(
                actor_id=actor_id,
                action="department.save",
                subject_id=department.id,
                detail=f"{department.name}, {department.city}, active={department.is_active}",
            )
        )
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        if exc.orig.diag.constraint_name == "uq_departments_city_name":
            raise HTTPException(
                status_code=409, detail="Department name and city already exist"
            ) from exc
        raise
    invalidate_dashboard()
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
    return save_department(session, department, user.id)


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
    if (department.name, department.city) != (data.name, data.city):
        from app.intelligence_models import Responsibility

        if session.scalar(
            select(Responsibility.revision).where(Responsibility.department_id == department.id)
        ):
            raise HTTPException(
                409, "Remove reviewed responsibilities before changing the department name or city"
            )
    for key, value in data.model_dump(exclude={"expected"}).items():
        setattr(department, key, value)
    return save_department(session, department, user.id)


@router.get("/departments/{department_id}/operators", response_model=OperatorPage)
def list_department_operators(
    department_id: UUID,
    session: Database,
    response: Response,
    user: Administrator,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    response.headers["Cache-Control"] = "no-store"
    if session.get(Department, department_id) is None:
        raise HTTPException(status_code=404, detail="Department not found")
    members = select(DepartmentOperator.user_id).where(
        DepartmentOperator.department_id == department_id
    )
    return {
        "items": session.scalars(
            select(User)
            .where(User.id.in_(members))
            .order_by(User.email, User.id)
            .limit(limit)
            .offset(offset)
        ).all(),
        "total": session.scalar(
            select(func.count())
            .select_from(DepartmentOperator)
            .where(DepartmentOperator.department_id == department_id)
        ),
        "limit": limit,
        "offset": offset,
    }


@router.post("/departments/{department_id}/operators", status_code=201, response_model=UserOutput)
def add_department_operator(
    department_id: UUID,
    data: OperatorInput,
    session: Database,
    response: Response,
    user: Administrator,
):
    response.headers["Cache-Control"] = "no-store"
    # Serialize membership/role changes per account, while allowing audit FK checks.
    target = session.scalar(
        select(User).where(User.email == str(data.email).lower()).with_for_update(key_share=True)
    )
    if target is None:
        raise HTTPException(status_code=404, detail="Registered account not found")
    if target.role_name not in {"citizen", "department_operator"}:
        raise HTTPException(
            status_code=409, detail="Administrator accounts cannot become operators"
        )
    if (
        target.role_name == "citizen"
        and session.scalar(
            select(DepartmentOperator.department_id)
            .where(DepartmentOperator.user_id == target.id)
            .limit(1)
        )
        is not None
    ):
        raise HTTPException(
            status_code=409, detail="Review existing memberships before changing role"
        )
    department = session.get(Department, department_id, with_for_update={"read": True})
    if department is None:
        raise HTTPException(status_code=404, detail="Department not found")
    if not department.is_active:
        raise HTTPException(status_code=409, detail="Choose an active department")
    membership = session.get(DepartmentOperator, (target.id, department_id))
    if membership is None:
        session.add(DepartmentOperator(user_id=target.id, department_id=department_id))
    else:
        response.status_code = 200
    target.role_name = "department_operator"
    if user is not None:
        session.add(
            AuditEvent(
                actor_id=user.id,
                action="operator.add",
                subject_id=target.id,
                detail=f"Department {department_id}",
            )
        )
    session.commit()
    session.refresh(target)
    return target


@router.delete("/departments/{department_id}/operators/{operator_id}", status_code=204)
def remove_department_operator(
    department_id: UUID,
    operator_id: UUID,
    session: Database,
    response: Response,
    user: Administrator,
):
    response.headers["Cache-Control"] = "no-store"
    target = session.scalar(
        select(User).where(User.id == operator_id).with_for_update(key_share=True)
    )
    if target is None or session.get(Department, department_id) is None:
        raise HTTPException(status_code=404, detail="Account or department not found")
    membership = session.get(DepartmentOperator, (operator_id, department_id))
    if membership is not None:
        session.delete(membership)
        session.flush()
        remaining = session.scalar(
            select(DepartmentOperator.department_id)
            .where(DepartmentOperator.user_id == operator_id)
            .limit(1)
        )
        if remaining is None and target.role_name == "department_operator":
            target.role_name = "citizen"
        if user is not None:
            session.add(
                AuditEvent(
                    actor_id=user.id,
                    action="operator.remove",
                    subject_id=target.id,
                    detail=f"Department {department_id}",
                )
            )
        session.commit()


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
    if complaint.department_id != data.department_id:
        session.add(
            Notification(
                user_id=complaint.user_id,
                complaint_id=complaint.id,
                message=f"Department assignment updated for complaint {complaint.id}.",
            )
        )
        session.add(
            AuditEvent(
                actor_id=user.id,
                action="complaint.assignment",
                subject_id=complaint.id,
                detail=f"{complaint.department_id} -> {data.department_id}",
            )
        )
    complaint.department_id = data.department_id
    if data.department_id is None and complaint.status == ComplaintStatus.ASSIGNED:
        complaint.status = ComplaintStatus.ACKNOWLEDGED
        record_status(
            session, complaint, user.id, ComplaintStatus.ASSIGNED, "Department assignment cleared."
        )
    if data.department_id is not None and complaint.status == ComplaintStatus.ACKNOWLEDGED:
        complaint.status = ComplaintStatus.ASSIGNED
        record_status(
            session, complaint, user.id, ComplaintStatus.ACKNOWLEDGED, "Assigned to a department."
        )
    owner_id = complaint.user_id
    session.commit()
    invalidate_dashboard(owner_id)
    session.refresh(complaint)
    return staff_detail(session, complaint)
