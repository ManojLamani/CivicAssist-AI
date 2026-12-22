import json
import math
from pathlib import Path


def benchmark_cases(records, name="civic"):
    path = Path(__file__).resolve().parents[2] / "benchmarks" / f"{name}.json"
    dataset = json.loads(path.read_text(encoding="utf-8"))
    cases = []
    for case in dataset["cases"]:
        relevant = [
            row["id"]
            for row in records
            if row["url"] == case.get("source_url", dataset.get("source_url"))
            and all(
                term.casefold() in " ".join(row["text"].split()).casefold()
                for term in case["relevant_all_terms"]
            )
        ]
        if not relevant:
            raise ValueError(f"Missing reviewed passage for {case['question']}")
        cases.append({"question": case["question"], "relevant_ids": relevant})
    return {"note": dataset["note"], "cases": cases, "k": 3}


def compare_retrieval(session, cases, k):
    from app.rag.retrieval import retrieve

    result = {}
    for mode in ["bm25", "dense", "hybrid", "reranked"]:
        measurements = []
        warnings = []
        ranked_ids = []
        for case in cases:
            rows, issues = retrieve(session, case["question"], mode=mode, limit=k)
            warnings.extend(issues)
            ranked_ids.append([row["id"] for row in rows])
            measurements.append(retrieval_metrics(ranked_ids[-1], case["relevant_ids"], k))
        result[mode] = {
            "available": not warnings,
            "warnings": list(dict.fromkeys(warnings)),
            "ranked_ids": ranked_ids,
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
