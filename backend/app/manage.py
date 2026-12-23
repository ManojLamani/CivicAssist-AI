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
from app.rag.ingestion import ingest_document, record_failure

CATALOG = Path(__file__).resolve().parents[1] / "knowledge_sources.json"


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
    if email is None and path != CATALOG:
        raise ValueError("Initial setup only accepts the bundled catalog")
    sources = [
        DocumentInput.model_validate(item)
        for item in json.loads(Path(path).read_text(encoding="utf-8"))
    ]
    jobs = []
    with Session(get_engine()) as session:
        actor = None
        if email is None:
            if session.scalar(select(User.id).limit(1)):
                raise ValueError("Setup is closed. Use import-sources with an administrator")
        else:
            actor = session.scalar(select(User).where(User.email == email))
        if email is not None and (actor is None or actor.role_name != "administrator"):
            raise ValueError("Use an existing administrator email")
        for source in sources:
            row = session.scalar(
                select(Document).where(Document.source_url == source.source_url).with_for_update()
            )
            if row is None:
                row = Document(**source.model_dump())
                session.add(row)
                session.flush()
            elif not actor and (row.current_version or not row.is_active):
                continue
            if row.status in {"queued", "processing"} and row.job_id:
                continue
            row.status = "queued"
            row.job_id = uuid4()
            if actor:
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
    failed = False
    for document_id, job_id in jobs:
        try:
            status = ingest_document(document_id, job_id)
        except Exception as exc:
            updated = record_failure(document_id, job_id, type(exc).__name__)
            status = "failed" if updated else "superseded"
        print(document_id, status, flush=True)
        failed |= status == "failed"
    if failed:
        raise RuntimeError("Some sources failed. Check document status before retrying.")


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


def evaluate_smoke(output, benchmark="pib-smoke"):
    from app.rag.evaluation import benchmark_cases, compare_retrieval
    from app.rag.retrieval import corpus

    with Session(get_engine()) as session:
        records = corpus(session)
        dataset = benchmark_cases(records, benchmark)
        payload = {
            **dataset,
            "document_versions": {row["document_id"]: row["version"] for row in records},
            "retrieval": compare_retrieval(session, dataset["cases"], dataset["k"]),
            "generation_metrics": None,
        }
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    Path(output).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print("Measured retrieval results saved to", output)
    if any(not mode["available"] for mode in payload["retrieval"].values()):
        raise RuntimeError("One or more retrieval modes failed. Review the output warnings.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("cache-models")
    commands.add_parser("initialize-catalog", help="Seed bundled public documents before signup")
    evaluation = commands.add_parser("evaluate-smoke")
    evaluation.add_argument("--benchmark", choices=["pib-smoke", "civic"], default="pib-smoke")
    evaluation.add_argument("--output", default=".data/retrieval-smoke.json")
    bootstrap = commands.add_parser("bootstrap-admin")
    bootstrap.add_argument("--email", required=True)
    sources = commands.add_parser("import-sources")
    sources.add_argument("--email", required=True)
    sources.add_argument("--file", default=str(CATALOG))
    args = parser.parse_args()
    if args.command == "cache-models":
        cache_models()
    elif args.command == "initialize-catalog":
        import_sources(None, CATALOG)
    elif args.command == "evaluate-smoke":
        evaluate_smoke(args.output, args.benchmark)
    elif args.command == "bootstrap-admin":
        bootstrap_admin(args.email.strip().lower())
    else:
        import_sources(args.email.strip().lower(), args.file)


if __name__ == "__main__":
    main()
