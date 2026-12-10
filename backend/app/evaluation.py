from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.admin import Administrator
from app.auth import Database
from app.rag.evaluation import retrieval_metrics
from app.rag.retrieval import corpus, retrieve

router = APIRouter(prefix="/api/v1/knowledge", tags=["retrieval evaluation"])


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=2000)
    relevant_ids: list[UUID] = Field(min_length=1, max_length=100)


class EvaluationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cases: list[EvaluationCase] = Field(min_length=1, max_length=20)
    k: int = Field(default=5, ge=1, le=20)


@router.get("/documents/{document_id}/chunks")
def document_chunks(document_id: UUID, session: Database, user: Administrator):
    return [item for item in corpus(session) if item["document_id"] == str(document_id)]


@router.post("/evaluate")
def evaluate(data: EvaluationInput, session: Database, user: Administrator):
    available = {item["id"] for item in corpus(session)}
    if any(str(key) not in available for case in data.cases for key in case.relevant_ids):
        raise HTTPException(422, "Gold IDs must refer to current active document chunks")
    result = {}
    for mode in ["bm25", "dense", "hybrid", "reranked"]:
        cases = []
        warnings = []
        for case in data.cases:
            rows, issues = retrieve(session, case.question, mode=mode, limit=data.k)
            warnings.extend(issues)
            cases.append(
                retrieval_metrics(
                    [row["id"] for row in rows], [str(key) for key in case.relevant_ids], data.k
                )
            )
        result[mode] = {
            "available": not warnings,
            "warnings": list(dict.fromkeys(warnings)),
            "metrics": {key: sum(item[key] for item in cases) / len(cases) for key in cases[0]}
            if not warnings
            else None,
        }
    return {
        "k": data.k,
        "case_count": len(data.cases),
        "retrieval": result,
        "generation_metrics": {
            "answer_relevance": None,
            "faithfulness": None,
            "citation_accuracy": None,
        },
        "note": (
            "Generation metrics require reviewed answer judgments; no scores are invented. "
            "Save this response with your gold dataset and document versions."
        ),
    }
