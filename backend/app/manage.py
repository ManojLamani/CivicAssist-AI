"""Explicit operator commands; never run account or corpus mutations on startup."""

import argparse
import json
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import intelligence_models as intelligence_models
from app.community_models import AuditEvent
from app.database import get_engine
from app.knowledge import DocumentInput
from app.knowledge_models import Document
from app.models import User
from app.rag.ingestion import ingest_document


def cache_models():
    from huggingface_hub import snapshot_download

    from app.rag.models import embedder, reranker

    embedder()
    reranker()
    snapshot_download(
        "Systran/faster-whisper-small",
        revision="536b0662742c02347bc0e980a01041f333bce120",
        allow_patterns=["*.json", "*.txt", "*.bin"],
    )
    print("Embedding, reranking and speech model caches are ready.")


def import_sources(email, path):
    sources = [
        DocumentInput.model_validate(item)
        for item in json.loads(Path(path).read_text(encoding="utf-8"))
    ]
    jobs = []
    with Session(get_engine()) as session:
        actor = session.scalar(select(User).where(User.email == email))
        if actor is None or actor.role_name != "administrator":
            raise ValueError("Use an existing administrator email")
        for source in sources:
            row = session.scalar(
                select(Document).where(Document.source_url == source.source_url).with_for_update()
            )
            if row is None:
                row = Document(**source.model_dump())
                session.add(row)
                session.flush()
            if row.status in {"queued", "processing"} and row.job_id:
                continue
            row.status = "queued"
            row.job_id = uuid4()
            session.add(
                AuditEvent(
                    actor_id=actor.id,
                    action="knowledge.queue",
                    subject_id=row.id,
                    detail="Explicit source catalog import",
                )
            )
            jobs.append((str(row.id), str(row.job_id)))
        session.commit()
    for document_id, job_id in jobs:
        print(document_id, ingest_document(document_id, job_id))


def bootstrap_admin(email):
    with Session(get_engine()) as session:
        # Serialize bootstrap attempts, without granting rights during normal registration.
        from sqlalchemy import text

        session.execute(text("SELECT pg_advisory_xact_lock(87321244)"))
        if session.scalar(select(User.id).where(User.role_name == "administrator")):
            raise ValueError("An administrator already exists; bootstrap is disabled")
        user = session.scalar(select(User).where(User.email == email).with_for_update())
        if user is None or user.role_name != "citizen":
            raise ValueError("Register this citizen account first")
        user.role_name = "administrator"
        session.add(
            AuditEvent(
                actor_id=user.id,
                action="account.bootstrap",
                subject_id=user.id,
                detail="First administrator explicitly provisioned by deployment operator",
            )
        )
        session.commit()
    print("First administrator provisioned; sign in again.")


def evaluate_smoke(output):
    from app.rag.evaluation import compare_retrieval
    from app.rag.retrieval import corpus

    dataset = json.loads(
        (Path(__file__).resolve().parents[1] / "benchmarks/pib-smoke.json").read_text(
            encoding="utf-8"
        )
    )
    with Session(get_engine()) as session:
        records = [row for row in corpus(session) if row["url"] == dataset["source_url"]]
        cases = []
        for case in dataset["cases"]:
            relevant = [
                row["id"]
                for row in records
                if all(
                    term.casefold() in row["text"].casefold() for term in case["relevant_all_terms"]
                )
            ]
            if not relevant:
                raise ValueError("Ingest the catalog PIB source and review the smoke labels first")
            cases.append({"question": case["question"], "relevant_ids": relevant})
        payload = {
            "note": dataset["note"],
            "cases": cases,
            "k": 3,
            "document_versions": {row["document_id"]: row["version"] for row in records},
            "retrieval": compare_retrieval(session, cases, 3),
            "generation_metrics": None,
        }
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print("Measured smoke results saved to", output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("cache-models")
    evaluation = commands.add_parser("evaluate-smoke")
    evaluation.add_argument("--output", default=".data/retrieval-smoke.json")
    bootstrap = commands.add_parser("bootstrap-admin")
    bootstrap.add_argument("--email", required=True)
    sources = commands.add_parser("import-sources")
    sources.add_argument("--email", required=True)
    sources.add_argument(
        "--file", default=str(Path(__file__).resolve().parents[1] / "knowledge_sources.json")
    )
    args = parser.parse_args()
    if args.command == "cache-models":
        cache_models()
    elif args.command == "evaluate-smoke":
        evaluate_smoke(args.output)
    elif args.command == "bootstrap-admin":
        bootstrap_admin(args.email.strip().lower())
    else:
        import_sources(args.email.strip().lower(), args.file)


if __name__ == "__main__":
    main()
