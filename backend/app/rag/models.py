import os
from functools import lru_cache
from threading import BoundedSemaphore

embedding_gate = BoundedSemaphore(1)
reranking_gate = BoundedSemaphore(1)


@lru_cache
def embedder():
    import torch
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(int(os.getenv("MODEL_THREADS", "2")))
    return SentenceTransformer(
        os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3"),
        revision=os.getenv("EMBEDDING_REVISION", "5617a9f61b028005a4858fdac845db406aefb181"),
        trust_remote_code=False,
    )


def embed(texts):
    if not embedding_gate.acquire(timeout=2):
        raise RuntimeError("Embedding service is busy")
    try:
        return (
            embedder()
            .encode(texts, normalize_embeddings=True, batch_size=8, show_progress_bar=False)
            .tolist()
        )
    finally:
        embedding_gate.release()


@lru_cache
def reranker():
    from sentence_transformers import CrossEncoder

    return CrossEncoder(
        os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"),
        revision=os.getenv("RERANKER_REVISION", "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e"),
        trust_remote_code=False,
        max_length=1024,
    )


def rerank(query, records):
    if not records:
        return []
    if not reranking_gate.acquire(timeout=2):
        raise RuntimeError("Reranking service is busy")
    try:
        scores = reranker().predict([(query, item["text"]) for item in records], batch_size=4)
    finally:
        reranking_gate.release()
    threshold = float(os.getenv("RERANK_MIN_SCORE", ".2"))
    if not 0 <= threshold <= 1:
        raise ValueError("Reranking threshold must be between zero and one")
    return [
        record
        for score, record in sorted(
            zip(scores.tolist(), records), key=lambda item: item[0], reverse=True
        )
        if score >= threshold
    ]
