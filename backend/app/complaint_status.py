from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cache import invalidate_dashboard
from app.community_models import AuditEvent, Notification
from app.models import (
    Complaint,
    ComplaintStatus,
    ComplaintStatusHistory,
    Department,
    DepartmentOperator,
)

TRANSITIONS = {
    ComplaintStatus.SUBMITTED: (ComplaintStatus.ACKNOWLEDGED,),
    ComplaintStatus.ACKNOWLEDGED: (ComplaintStatus.ASSIGNED, ComplaintStatus.IN_PROGRESS),
    ComplaintStatus.ASSIGNED: (ComplaintStatus.IN_PROGRESS,),
    ComplaintStatus.IN_PROGRESS: (ComplaintStatus.RESOLVED,),
    ComplaintStatus.RESOLVED: (ComplaintStatus.IN_PROGRESS, ComplaintStatus.CLOSED),
    ComplaintStatus.CLOSED: (),
}


def operator_departments(user_id: UUID):
    return (
        select(Department.id)
        .join(DepartmentOperator)
        .where(DepartmentOperator.user_id == user_id, Department.is_active.is_(True))
    )


def record_status(
    session: Session, complaint: Complaint, actor_id: UUID, previous: str | None, note: str
):
    session.add(
        Notification(
            user_id=complaint.user_id,
            complaint_id=complaint.id,
            message=f"Complaint {complaint.id}: {complaint.status.replace('_', ' ')}.",
        )
    )
    session.add(
        AuditEvent(
            actor_id=actor_id,
            subject_id=complaint.id,
            action="complaint.status",
            detail=f"{previous or 'new'} -> {complaint.status}: {note}",
        )
    )
    session.add(
        ComplaintStatusHistory(
            complaint_id=complaint.id,
            actor_id=actor_id,
            from_status=previous,
            to_status=complaint.status,
            note=note,
            **({"created_at": complaint.created_at} if previous is None else {}),
        )
    )


def change_status(
    session: Session,
    complaint_id: UUID,
    actor_id: UUID,
    expected: ComplaintStatus,
    target: ComplaintStatus,
    note: str,
    *,
    operator_id: UUID | None = None,
) -> Complaint:
    complaint = session.get(Complaint, complaint_id, with_for_update=True, populate_existing=True)
    if complaint is None:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if (
        operator_id is not None
        and session.scalar(
            operator_departments(operator_id)
            .where(Department.id == complaint.department_id)
            .with_for_update(read=True, of=(Department, DepartmentOperator))
        )
        is None
    ):
        raise HTTPException(status_code=404, detail="Complaint not found")
    if (
        complaint.status != expected
        or target not in TRANSITIONS[ComplaintStatus(complaint.status)]
        or (target == ComplaintStatus.ASSIGNED and complaint.department_id is None)
    ):
        raise HTTPException(
            status_code=409, detail="Status changed or transition not allowed; refresh and review"
        )
    previous = complaint.status
    complaint.status = target
    record_status(session, complaint, actor_id, previous, note)
    owner_id = complaint.user_id
    session.commit()
    invalidate_dashboard(owner_id)
    session.refresh(complaint)
    return complaint
