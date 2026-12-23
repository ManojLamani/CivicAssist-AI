from datetime import UTC, date, datetime, time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Numeric, cast, func, select

from app.auth import Database, UserOutput, get_current_user
from app.cache import cached_dashboard
from app.community_models import AuditEvent, Feedback, Notification
from app.complaint_status import operator_departments
from app.models import Complaint, ComplaintStatusHistory, Department, DepartmentOperator, User

router = APIRouter(prefix="/api/v1", tags=["citizen services"])
CurrentUser = Annotated[User, Depends(get_current_user)]


def accessible_complaint(session, complaint_id, user, lock=False):
    complaint = session.get(Complaint, complaint_id, with_for_update=lock, populate_existing=True)
    if complaint is None:
        raise HTTPException(404, "Complaint not found")
    allowed = user.role_name == "administrator" or (
        user.role_name == "citizen" and complaint.user_id == user.id
    )
    if user.role_name == "department_operator":
        query = operator_departments(user.id).where(Department.id == complaint.department_id)
        if lock:
            query = query.with_for_update(read=True, of=(Department, DepartmentOperator))
        allowed = session.scalar(query) is not None
    if not allowed:
        raise HTTPException(404, "Complaint not found")
    return complaint


class ProfileInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    full_name: str = Field(min_length=1, max_length=160)


@router.patch("/profile", response_model=UserOutput)
def update_profile(data: ProfileInput, session: Database, user: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    user.full_name = data.full_name
    session.commit()
    return user


class NotificationOutput(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    complaint_id: UUID
    message: str
    read_at: datetime | None
    created_at: datetime


@router.get("/notifications", response_model=list[NotificationOutput])
def notifications(
    session: Database,
    user: CurrentUser,
    response: Response,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=100000)] = 0,
):
    response.headers["Cache-Control"] = "no-store"
    return session.scalars(
        select(Notification)
        .where(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()


@router.patch("/notifications/{notification_id}/read", status_code=204)
def mark_read(notification_id: UUID, session: Database, user: CurrentUser):
    item = session.scalar(
        select(Notification)
        .where(Notification.id == notification_id, Notification.user_id == user.id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(404, "Notification not found")
    item.read_at = item.read_at or datetime.now(UTC)
    session.commit()


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    rating: int = Field(ge=1, le=5, strict=True)
    note: str = Field(default="", max_length=1000)


class FeedbackOutput(FeedbackInput):
    model_config = ConfigDict(from_attributes=True)


@router.get("/complaints/{complaint_id}/feedback", response_model=FeedbackOutput | None)
def read_feedback(complaint_id: UUID, session: Database, user: CurrentUser):
    accessible_complaint(session, complaint_id, user)
    return session.get(Feedback, complaint_id)


@router.post("/complaints/{complaint_id}/feedback", response_model=FeedbackOutput)
def feedback(complaint_id: UUID, data: FeedbackInput, session: Database, user: CurrentUser):
    complaint = accessible_complaint(session, complaint_id, user, lock=True)
    if user.role_name != "citizen" or complaint.user_id != user.id:
        raise HTTPException(403, "Only the submitting citizen can provide feedback")
    if complaint.status not in {"resolved", "closed"}:
        raise HTTPException(409, "Feedback is available after resolution")
    if session.get(Feedback, complaint_id):
        raise HTTPException(409, "Feedback has already been submitted")
    item = Feedback(complaint_id=complaint_id, **data.model_dump())
    session.add(item)
    session.commit()
    return item


@router.get("/map/nearby")
def nearby(
    session: Database,
    user: CurrentUser,
    response: Response,
    latitude: Annotated[float, Query(ge=-90, le=90)],
    longitude: Annotated[float, Query(ge=-180, le=180)],
    radius: Annotated[int, Query(ge=100, le=50000)] = 5000,
    category: str | None = None,
    status: str | None = None,
    since: date | None = None,
    until: date | None = None,
):
    response.headers["Cache-Control"] = "no-store"
    point = func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326)
    from geoalchemy2 import Geography

    query = select(Complaint).where(
        func.ST_DWithin(
            Complaint.position, func.cast(point, Geography("POINT", srid=4326)), radius + 150
        )
    )
    coarse_lat = func.round(cast(Complaint.latitude, Numeric), 3)
    coarse_lon = func.round(cast(Complaint.longitude, Numeric), 3)
    coarse_point = func.cast(
        func.ST_SetSRID(func.ST_MakePoint(coarse_lon, coarse_lat), 4326),
        Geography("POINT", srid=4326),
    )
    query = query.where(
        func.ST_DWithin(coarse_point, func.cast(point, Geography("POINT", srid=4326)), radius)
    )
    if category:
        query = query.where(Complaint.category == category)
    if status:
        query = query.where(Complaint.status == status)
    if since and until and since > until:
        raise HTTPException(422, "Start date must be before end date")
    if since:
        query = query.where(Complaint.created_at >= datetime.combine(since, time.min, UTC))
    if until:
        query = query.where(Complaint.created_at <= datetime.combine(until, time.max, UTC))
    if user.role_name == "department_operator":
        query = query.where(Complaint.department_id.in_(operator_departments(user.id)))
    rows = session.execute(
        query.add_columns(coarse_lat, coarse_lon).order_by(Complaint.created_at.desc()).limit(200)
    ).all()
    # Shared map never exposes free text, names, addresses, photos, or exact coordinates.
    return [
        {
            "id": row.id,
            "category": row.category,
            "status": row.status,
            "latitude": float(shared_lat),
            "longitude": float(shared_lon),
            "date": row.created_at.date(),
        }
        for row, shared_lat, shared_lon in rows
    ]


@router.get("/dashboard")
def dashboard(session: Database, user: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    scope = []
    group = "staff"
    audience = user.role_name
    if user.role_name == "citizen":
        group = str(user.id)
        scope = [Complaint.user_id == user.id]
    elif user.role_name == "department_operator":
        departments = session.scalars(operator_departments(user.id).order_by(Department.id)).all()
        audience += ":" + ",".join(map(str, departments))
        scope = [Complaint.department_id.in_(departments)]
    stats = cached_dashboard(
        group, audience, lambda: dashboard_stats(session, scope, user.role_name)
    )
    unread = session.scalar(
        select(func.count())
        .select_from(Notification)
        .where(Notification.user_id == user.id, Notification.read_at.is_(None))
    )
    return {**stats, "unread": unread}


def dashboard_stats(session, scope, role):
    statuses = dict(
        session.execute(
            select(Complaint.status, func.count()).where(*scope).group_by(Complaint.status)
        ).all()
    )
    categories = dict(
        session.execute(
            select(Complaint.category, func.count()).where(*scope).group_by(Complaint.category)
        ).all()
    )
    daily = session.execute(
        select(func.date(Complaint.created_at), func.count())
        .where(*scope)
        .group_by(func.date(Complaint.created_at))
        .order_by(func.date(Complaint.created_at))
    ).all()
    month = func.to_char(Complaint.created_at, "YYYY-MM")
    months = session.execute(
        select(month, func.count()).where(*scope).group_by(month).order_by(month)
    ).all()
    performance = []
    if role != "citizen":
        resolved = (
            select(
                ComplaintStatusHistory.complaint_id,
                func.min(ComplaintStatusHistory.created_at).label("first_resolved"),
            )
            .where(ComplaintStatusHistory.to_status == "resolved")
            .group_by(ComplaintStatusHistory.complaint_id)
            .subquery()
        )
        rows = session.execute(
            select(
                Department.name,
                func.count(),
                func.count().filter(Complaint.status.in_(["resolved", "closed"])),
                func.avg(
                    func.extract("epoch", resolved.c.first_resolved - Complaint.created_at) / 3600
                ),
            )
            .select_from(Complaint)
            .outerjoin(Department, Complaint.department_id == Department.id)
            .outerjoin(resolved, resolved.c.complaint_id == Complaint.id)
            .where(*scope)
            .group_by(Department.id, Department.name)
            .order_by(func.count().desc())
        ).all()
        performance = [
            {
                "department": name or "Unassigned",
                "total": total,
                "resolved": done,
                "mean_first_resolution_hours": round(float(hours), 1)
                if hours is not None
                else None,
            }
            for name, total, done, hours in rows
        ]
    return {
        "total": sum(statuses.values()),
        "statuses": statuses,
        "categories": categories,
        "daily": [{"date": str(day), "count": count} for day, count in daily],
        "monthly": [{"month": month, "count": count} for month, count in months],
        "departments": performance,
    }


@router.get("/admin/audit")
def audit(session: Database, user: CurrentUser, offset: Annotated[int, Query(ge=0, le=100000)] = 0):
    if user.role_name != "administrator":
        raise HTTPException(403, "Administrator access required")
    rows = session.scalars(
        select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(50).offset(offset)
    ).all()
    return [
        {
            "id": row.id,
            "actor_id": row.actor_id,
            "action": row.action,
            "subject_id": row.subject_id,
            "detail": row.detail,
            "created_at": row.created_at,
        }
        for row in rows
    ]
