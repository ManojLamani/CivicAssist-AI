import json
import os
from datetime import date
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.admin import Administrator
from app.auth import Database
from app.community import CurrentUser
from app.community_models import AuditEvent
from app.knowledge_models import Conversation, Document, Message
from app.rag.generation import answer_question, detect_language
from app.rag.ingestion import validate_source
from app.rag.retrieval import retrieve
from app.workers.celery_app import celery_app

router = APIRouter(prefix="/api/v1", tags=["knowledge and assistant"])


class DocumentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=3, max_length=300)
    source_url: str = Field(max_length=2048)
    publisher: str = Field(min_length=2, max_length=200)
    category: str = Field(min_length=2, max_length=80)
    publication_date: date | None = None
    source_updated_date: date | None = None

    @field_validator("source_url")
    @classmethod
    def government_source(cls, value):
        validate_source(value)
        return value


class DocumentOutput(DocumentInput):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    current_version: int
    status: str
    error: str | None
    is_active: bool


def queue_document(session, document, user, force=False):
    document.job_id = uuid4()
    document.status = "queued"
    document.error = None
    session.add(
        AuditEvent(
            actor_id=user.id,
            action="knowledge.queue",
            subject_id=document.id,
            detail=document.source_url,
        )
    )
    session.commit()
    try:
        celery_app.send_task(
            "civicassist.knowledge.ingest", args=[str(document.id), str(document.job_id), force]
        )
    except Exception:
        document.status = "failed"
        document.error = "Worker queue unavailable. Start Redis and the worker, then retry."
        session.commit()
    return document


@router.post("/knowledge/documents", response_model=DocumentOutput, status_code=201)
def create_document(data: DocumentInput, session: Database, user: Administrator):
    item = Document(id=uuid4(), **data.model_dump())
    session.add(item)
    try:
        session.flush()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "This source URL is already registered") from exc
    return queue_document(session, item, user)


@router.get("/knowledge/documents", response_model=list[DocumentOutput])
def list_documents(
    session: Database, user: Administrator, offset: int = Query(default=0, ge=0, le=100000)
):
    return session.scalars(
        select(Document).order_by(Document.created_at.desc()).offset(offset).limit(50)
    ).all()


@router.post("/knowledge/documents/{document_id}/reindex", response_model=DocumentOutput)
def reindex(document_id: UUID, session: Database, user: Administrator):
    item = session.get(Document, document_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Document not found")
    return queue_document(session, item, user, force=True)


class ActiveInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    is_active: bool = Field(strict=True)


@router.patch("/knowledge/documents/{document_id}", response_model=DocumentOutput)
def set_active(document_id: UUID, data: ActiveInput, session: Database, user: Administrator):
    item = session.get(Document, document_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Document not found")
    item.is_active = data.is_active
    session.add(
        AuditEvent(
            actor_id=user.id,
            action="knowledge.active",
            subject_id=item.id,
            detail=str(data.is_active),
        )
    )
    session.commit()
    return item


class QuestionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=2000)
    conversation_id: UUID | None = None
    category: str | None = Field(default=None, max_length=80)
    generate: bool = Field(default=False, strict=True)


@router.get("/assistant/conversations")
def conversations(session: Database, user: CurrentUser):
    rows = session.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.created_at.desc())
        .limit(50)
    ).all()
    return [{"id": row.id, "title": row.title, "created_at": row.created_at} for row in rows]


@router.get("/assistant/conversations/{conversation_id}")
def conversation(conversation_id: UUID, session: Database, user: CurrentUser):
    row = session.get(Conversation, conversation_id)
    if row is None or row.user_id != user.id:
        raise HTTPException(404, "Conversation not found")
    rows = session.scalars(
        select(Message)
        .where(Message.conversation_id == row.id)
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(100)
    ).all()
    return [
        {"id": item.id, "role": item.role, "text": item.text, "sources": json.loads(item.citations)}
        for item in reversed(rows)
    ]


@router.post("/assistant/chat")
def chat(data: QuestionInput, session: Database, user: CurrentUser, response: Response):
    response.headers["Cache-Control"] = "no-store"
    history = []
    if data.conversation_id:
        thread = session.get(Conversation, data.conversation_id, with_for_update=True)
        if thread is None or thread.user_id != user.id:
            raise HTTPException(404, "Conversation not found")
        history = list(
            reversed(
                session.scalars(
                    select(Message.text)
                    .where(Message.conversation_id == thread.id, Message.role == "user")
                    .order_by(Message.created_at.desc())
                    .limit(3)
                ).all()
            )
        )
    else:
        thread = Conversation(user_id=user.id, title=data.question[:200])
        session.add(thread)
        session.flush()
    try:
        query = data.question
        alternatives = []
        query_warnings = []
        if data.generate and os.getenv("GEMINI_API_KEY"):
            from app.rag.query import understand

            try:
                query, alternatives = understand(data.question, history)
            except Exception:
                query_warnings.append("Query rewriting unavailable; original question retained.")
        records, warnings = retrieve(
            session, query, history, data.category, extra_queries=alternatives
        )
        warnings.extend(query_warnings)
        result = answer_question(query, records, detect_language(data.question), data.generate)
    except Exception as exc:
        session.rollback()
        raise HTTPException(
            503,
            "Knowledge unavailable or generated citations failed verification. Please retry.",
        ) from exc
    session.add(Message(conversation_id=thread.id, role="user", text=data.question))
    session.add(
        Message(
            conversation_id=thread.id,
            role="assistant",
            text=result["answer"],
            citations=json.dumps(result["sources"], ensure_ascii=False),
        )
    )
    session.commit()
    return {"conversation_id": thread.id, **result, "warnings": warnings}
