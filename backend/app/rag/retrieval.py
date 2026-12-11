import re
from collections import defaultdict

from qdrant_client import models
from rank_bm25 import BM25Okapi
from sqlalchemy import select

from app.knowledge_models import Document, DocumentChunk, DocumentVersion
from app.rag.ingestion import COLLECTION, vector_client
from app.rag.models import embed, rerank


def tokens(text):
    return re.findall(r"\w+", text.casefold())


def corpus(session, category=None):
    query = (
        select(DocumentChunk, Document, DocumentVersion.number)
        .join(DocumentVersion, DocumentChunk.version_id == DocumentVersion.id)
        .join(Document, DocumentVersion.document_id == Document.id)
        .where(Document.is_active.is_(True), DocumentVersion.number == Document.current_version)
    )
    if category:
        query = query.where(Document.category == category)
    rows = session.execute(query.limit(20001)).all()
    if len(rows) > 20000:
        raise ValueError("Knowledge corpus requires a narrower category filter")
    return [
        {
            "id": str(chunk.id),
            "text": chunk.text,
            "page": chunk.page,
            "heading": chunk.heading,
            "document_id": str(document.id),
            "version": version,
            "title": document.title,
            "url": document.source_url,
            "publisher": document.publisher,
            "publication_date": str(document.publication_date)
            if document.publication_date
            else None,
            "source_updated_date": str(document.source_updated_date)
            if document.source_updated_date
            else None,
            "ingested_at": document.ingested_at.isoformat() if document.ingested_at else None,
            "version_id": str(chunk.version_id),
        }
        for chunk, document, version in rows
    ]


def reciprocal_rank_fusion(rankings):
    scores = defaultdict(float)
    for ranking in rankings:
        for rank, key in enumerate(ranking, 1):
            scores[key] += 1 / (60 + rank)
    return sorted(scores, key=lambda key: (-scores[key], key))


def retrieve(
    session, question, history=(), category=None, mode="reranked", limit=6, extra_queries=()
):
    records = corpus(session, category)
    if not records:
        return [], []
    by_id = {item["id"]: item for item in records}
    queries = list(dict.fromkeys([question, *extra_queries]))[:3]
    if history and len(question) < 120:
        queries.append(f"{history[-1][:500]} {question}")
    rankings = []
    warnings = []
    if mode != "dense":
        index = BM25Okapi([tokens(item["text"]) for item in records])
        for query in queries:
            scores = index.get_scores(tokens(query))
            # With a tiny corpus BM25 IDF can be zero/negative; actual term overlap
            # still defines lexical candidates, rather than arbitrary zero-score rows.
            terms = set(tokens(query))
            matched = [
                i for i, item in enumerate(records) if terms.intersection(tokens(item["text"]))
            ]
            ranking = sorted(matched, key=lambda i: float(scores[i]), reverse=True)[:40]
            rankings.append([records[i]["id"] for i in ranking])
    if mode != "bm25":
        try:
            client = vector_client()
            vectors = embed(queries)
            versions = list({item["version_id"] for item in records})
            scope = models.Filter(
                must=[models.FieldCondition(key="version_id", match=models.MatchAny(any=versions))]
            )
            for vector in vectors:
                points = client.query_points(
                    COLLECTION, query=vector, query_filter=scope, limit=40, score_threshold=0.3
                ).points
                rankings.append([str(point.id) for point in points if str(point.id) in by_id])
        except Exception:
            warnings.append("Dense retrieval is unavailable; available keyword results are shown.")
    ranked = [by_id[key] for key in reciprocal_rank_fusion(rankings)[:24]]
    if mode == "reranked" and ranked:
        try:
            ranked = rerank(question, ranked)
        except Exception:
            warnings.append("Reranking is unavailable; hybrid ranking is retained.")
    # Prefer distinct passages, keeping source metadata attached.
    seen = set()
    result = []
    for item in ranked:
        signature = " ".join(item["text"].split()).casefold()
        if signature not in seen:
            seen.add(signature)
            result.append(item)
        if len(result) >= limit:
            break
    return result, warnings
