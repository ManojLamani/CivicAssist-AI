import math


def compare_retrieval(session, cases, k):
    from app.rag.retrieval import retrieve

    result = {}
    for mode in ["bm25", "dense", "hybrid", "reranked"]:
        measurements = []
        warnings = []
        for case in cases:
            rows, issues = retrieve(session, case["question"], mode=mode, limit=k)
            warnings.extend(issues)
            measurements.append(
                retrieval_metrics([row["id"] for row in rows], case["relevant_ids"], k)
            )
        result[mode] = {
            "available": not warnings,
            "warnings": list(dict.fromkeys(warnings)),
            "metrics": {
                key: sum(row[key] for row in measurements) / len(measurements)
                for key in measurements[0]
            }
            if not warnings
            else None,
        }
    return result


def retrieval_metrics(retrieved, relevant, k):
    relevant = set(relevant)
    ranked = list(dict.fromkeys(retrieved))[:k]
    hits = [int(item in relevant) for item in ranked]
    found = sum(hits)
    reciprocal = next((1 / (index + 1) for index, hit in enumerate(hits) if hit), 0)
    dcg = sum(hit / math.log2(index + 2) for index, hit in enumerate(hits))
    ideal = sum(1 / math.log2(index + 2) for index in range(min(len(relevant), k)))
    return {
        "precision_at_k": found / k,
        "recall_at_k": found / len(relevant) if relevant else 0,
        "mrr": reciprocal,
        "ndcg": dcg / ideal if ideal else 0,
        "context_precision": found / len(ranked) if ranked else 0,
        "context_recall": found / len(relevant) if relevant else 0,
    }
