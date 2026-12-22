"""Human-reviewed service scopes. A city reference does not establish ward jurisdiction."""

import hashlib
import json
import re
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.admin import Administrator
from app.auth import Database
from app.community import CurrentUser
from app.community_models import AuditEvent
from app.intelligence_models import Responsibility
from app.knowledge_models import Document, DocumentChunk, DocumentVersion
from app.models import ComplaintCategory, Department

router = APIRouter(prefix="/api/v1", tags=["department responsibilities"])


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    category: ComplaintCategory
    chunk_id: UUID
    scope: str = Field(min_length=5, max_length=300)
    expected_revision: UUID | None


def mappings(session, department_id=None, category=None):
    query = (
        select(Responsibility, Department, DocumentChunk, DocumentVersion, Document)
        .join(Department, Department.id == Responsibility.department_id)
        .join(DocumentChunk, DocumentChunk.id == Responsibility.chunk_id)
        .join(DocumentVersion, DocumentVersion.id == DocumentChunk.version_id)
        .join(Document, Document.id == DocumentVersion.document_id)
    )
    if department_id:
        query = query.where(Department.id == department_id)
    else:
        query = query.where(
            Department.is_active,
            Document.is_active,
            DocumentVersion.number == Document.current_version,
        )
    if category:
        query = query.where(Responsibility.category == category)
    return [
        {
            "department_id": str(dept.id),
            "name": dept.name,
            "city": dept.city,
            "category": rule.category,
            "scope": rule.scope,
            "chunk_id": str(chunk.id),
            "title": doc.title,
            "url": doc.source_url,
            "page": chunk.page,
            "version": version.number,
            **(
                {
                    "revision": rule.revision,
                    "current": doc.is_active and version.number == doc.current_version,
                }
                if department_id
                else {}
            ),
        }
        for rule, dept, chunk, version, doc in session.execute(
            query.order_by(Department.city, Department.name, Responsibility.category)
        )
    ]


def city_matches(city, location):
    return bool(re.search(r"(?<!\w)" + re.escape(city) + r"(?!\w)", location, re.IGNORECASE))


def service_references(session, category):
    """General civic guidance never authorizes a department assignment."""
    path = Path(__file__).resolve().parents[1] / "service_references.json"
    for source in json.loads(path.read_text(encoding="utf-8")):
        for service in source["services"]:
            if category not in service["categories"]:
                continue
            doc = session.scalar(
                select(Document).where(
                    Document.source_url == source["source_url"], Document.is_active
                )
            )
            if not doc:
                continue
            chunks = session.scalars(
                select(DocumentChunk.text)
                .join(DocumentVersion, DocumentChunk.version_id == DocumentVersion.id)
                .where(
                    DocumentVersion.document_id == doc.id,
                    DocumentVersion.number == doc.current_version,
                )
                .order_by(DocumentChunk.sequence)
            )
            body = " ".join(" ".join(chunks).split())
            start = body.find(source["start"])
            end = body.find(source["end"], start)
            if start < 0 or end < 0:
                continue
            passage = body[start : end + len(source["end"])]
            if hashlib.sha256(passage.encode()).hexdigest() != source["sha256"]:
                continue
            yield {
                "name": service["name"],
                "city": source["city"],
                "scope": service["scope"],
                "category": category,
                "title": doc.title,
                "url": doc.source_url,
                "version": doc.current_version,
                "page": None,
                "reference_only": True,
            }


@router.get("/departments/responsibilities")
def guidance(category: ComplaintCategory, session: Database, user: CurrentUser):
    return [*mappings(session, category=category), *service_references(session, category)]


@router.get("/admin/departments/{department_id}/responsibilities")
def reviews(department_id: UUID, session: Database, user: Administrator):
    return mappings(session, department_id)


@router.post("/admin/departments/{department_id}/responsibilities")
def review(department_id: UUID, data: Review, session: Database, user: Administrator):
    department = session.get(Department, department_id, with_for_update=True)
    if department is None or not department.is_active:
        raise HTTPException(404, "Active department required")
    row = session.get(Responsibility, (department_id, data.category), with_for_update=True)
    if (row.revision if row else None) != data.expected_revision:
        raise HTTPException(409, "Responsibility changed. Refresh and review.")
    source = session.scalar(
        select(Document)
        .join(DocumentVersion, DocumentVersion.document_id == Document.id)
        .join(DocumentChunk, DocumentChunk.version_id == DocumentVersion.id)
        .where(
            DocumentChunk.id == data.chunk_id,
            Document.is_active,
            DocumentVersion.number == Document.current_version,
        )
        .with_for_update(of=Document)
    )
    if source is None:
        raise HTTPException(422, "Review a current active source passage")
    if row is None:
        row = Responsibility(department_id=department_id, category=data.category)
        session.add(row)
    row.chunk_id, row.scope = data.chunk_id, data.scope
    row.reviewed_by, row.revision = user.id, uuid4()
    session.add(
        AuditEvent(
            actor_id=user.id,
            subject_id=department_id,
            action="responsibility.review",
            detail=f"{data.category} / {data.chunk_id} / {data.scope}",
        )
    )
    session.commit()
    return {"revision": row.revision}


@router.delete("/admin/departments/{department_id}/responsibilities/{category}", status_code=204)
def remove(
    department_id: UUID,
    category: ComplaintCategory,
    revision: UUID,
    session: Database,
    user: Administrator,
):
    row = session.get(Responsibility, (department_id, category), with_for_update=True)
    if row is None or row.revision != revision:
        raise HTTPException(409, "Responsibility changed. Refresh and review.")
    session.add(
        AuditEvent(
            actor_id=user.id,
            subject_id=department_id,
            action="responsibility.remove",
            detail=f"{category} / {row.chunk_id}",
        )
    )
    session.delete(row)
    session.commit()
