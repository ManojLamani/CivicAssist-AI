import json
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import select

from app.admin import Administrator
from app.auth import Database
from app.intelligence_models import EvaluationRun
from app.rag.evaluation import benchmark_cases, compare_retrieval
from app.rag.retrieval import corpus

router = APIRouter(prefix="/api/v1/knowledge", tags=["retrieval evaluation"])


class AnswerReview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    answer: str = Field(min_length=1, max_length=8000)
    relevant: bool = Field(strict=True)
    supported_claims: list[StrictBool] = Field(min_length=1, max_length=100)
    citations: dict[UUID, StrictBool] = Field(max_length=8)


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=2000)
    relevant_ids: list[UUID] = Field(min_length=1, max_length=100)
    review: AnswerReview | None = None


class EvaluationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cases: list[EvaluationCase] = Field(min_length=1, max_length=20)
    k: int = Field(default=5, ge=1, le=20)


@router.get("/documents/{document_id}/chunks")
def document_chunks(document_id: UUID, session: Database, user: Administrator):
    return [item for item in corpus(session) if item["document_id"] == str(document_id)]


@router.get("/benchmark")
def benchmark(session: Database, user: Administrator):
    try:
        return benchmark_cases(corpus(session))
    except ValueError as exc:
        raise HTTPException(409, "Index the complete catalog and check the passage labels") from exc


@router.post("/evaluate")
def evaluate(data: EvaluationInput, session: Database, user: Administrator):
    records = corpus(session)
    available = {item["id"] for item in records}
    if any(str(key) not in available for case in data.cases for key in case.relevant_ids):
        raise HTTPException(422, "Gold IDs must refer to current active document chunks")
    reviews = [case.review for case in data.cases if case.review is not None]
    if any(str(key) not in available for review in reviews for key in review.citations):
        raise HTTPException(422, "Reviewed citations must refer to current active chunks")
    result = compare_retrieval(session, data.model_dump(mode="json")["cases"], data.k)
    if available != {item["id"] for item in corpus(session)}:
        raise HTTPException(409, "The corpus changed during evaluation. Review and retry.")
    claims = [flag for review in reviews for flag in review.supported_claims]
    citations = [flag for review in reviews for flag in review.citations.values()]
    payload = {
        "k": data.k,
        "case_count": len(data.cases),
        "retrieval": result,
        "generation_metrics": {
            "answer_relevance": sum(r.relevant for r in reviews) / len(reviews)
            if reviews
            else None,
            "faithfulness": sum(claims) / len(claims) if claims else None,
            "citation_accuracy": sum(citations) / len(citations) if citations else None,
        },
        "review_counts": {
            "answers": len(reviews),
            "claims": len(claims),
            "citations": len(citations),
        },
        "note": (
            "Answer scores use reviewer judgments only. Missing judgments are unscored. "
            "The submitted labels and document versions are saved with this run."
        ),
    }
    payload["document_versions"] = {row["document_id"]: row["version"] for row in records}
    run = EvaluationRun(
        actor_id=user.id, result=json.dumps(payload), gold_cases=data.model_dump_json()
    )
    session.add(run)
    session.commit()
    return {**payload, "run_id": run.id, "created_at": run.created_at}


@router.get("/evaluations")
def evaluations(session: Database, user: Administrator):
    rows = session.scalars(
        select(EvaluationRun).order_by(EvaluationRun.created_at.desc()).limit(20)
    )
    return [
        {
            "id": row.id,
            "created_at": row.created_at,
            "result": json.loads(row.result),
            "gold_cases": json.loads(row.gold_cases),
        }
        for row in rows
    ]
