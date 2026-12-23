import hashlib
import io
import ipaddress
import socket
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urlparse
from uuid import UUID, uuid5

import httpx
import pymupdf as fitz
from qdrant_client import QdrantClient, models
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_engine
from app.knowledge_models import Document, DocumentChunk, DocumentVersion
from app.rag.models import embed

MAX_DOWNLOAD = 15 * 1024 * 1024
COLLECTION = "civic_documents_bge_m3"


def validate_source(url):
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or parsed.port not in {None, 443}
    ):
        raise ValueError("Use an HTTPS government source URL without credentials")
    if not (host.endswith(".gov.in") or host.endswith(".nic.in")):
        raise ValueError("Source must be hosted on an Indian government domain")
    return host


def download(url):
    host = validate_source(url)
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("Government source must resolve to public addresses")
    with httpx.Client(timeout=45, follow_redirects=False, trust_env=False) as client:
        with client.stream(
            "GET", url, headers={"User-Agent": "CivicAssist-Knowledge/1.0"}
        ) as response:
            response.raise_for_status()
            data = bytearray()
            for block in response.iter_bytes():
                data.extend(block)
                if len(data) > MAX_DOWNLOAD:
                    raise ValueError("Document exceeds 15 MB")
            content_type = response.headers.get("content-type", "").split(";")[0]
    return bytes(data), content_type


class HtmlText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "nav", "footer", "noscript", "title"}:
            self.skip += 1
        if not self.skip and tag in {"p", "h1", "h2", "h3", "li", "br", "label", "option", "td"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "nav", "footer", "noscript", "title"} and self.skip:
            self.skip -= 1

    def handle_data(self, text):
        if not self.skip:
            self.parts.append(text)


def extract_pages(data, content_type):
    if data.startswith(b"%PDF"):
        result = []
        with fitz.open(stream=data, filetype="pdf") as document:
            if len(document) > 500:
                raise ValueError("Document exceeds 500 pages")
            for number, page in enumerate(document, 1):
                text = page.get_text("text").strip()
                if len(text) < 30:
                    if page.rect.width * page.rect.height * 2.25 > 12_000_000:
                        raise ValueError("Scanned page is too large for OCR")
                    import pytesseract
                    from PIL import Image

                    pixmap = page.get_pixmap(matrix=fitz.Matrix(1.5, 1.5))
                    text = pytesseract.image_to_string(
                        Image.open(io.BytesIO(pixmap.tobytes("png"))), lang="eng+hin+kan"
                    )
                if text.strip():
                    result.append((number, text))
        return result
    if content_type in {"text/html", "application/xhtml+xml"}:
        parser = HtmlText()
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1252", errors="replace")
        parser.feed(text)
        if not "".join(parser.parts).strip():
            raise ValueError("No usable static text. Register a direct document URL.")
        return [(None, "".join(parser.parts))]
    raise ValueError("Only PDF and HTML government documents are supported")


def chunk_pages(pages, size=1600, overlap=200):
    if not 0 <= overlap < size:
        raise ValueError("Chunk overlap must be smaller than chunk size")
    chunks = []
    for page, text in pages:
        lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
        heading = ""
        section = []

        def flush():
            body = "\n".join(section)
            start = 0
            while start < len(body):
                end = min(start + size, len(body))
                if end < len(body):
                    split = max(
                        body.rfind(separator, start + size // 2, end)
                        for separator in [". ", "\n", " "]
                    )
                    if split > start:
                        end = split + 1
                part = body[start:end].strip()
                if len(part) >= 30:
                    chunks.append({"page": page, "heading": heading[:300], "text": part})
                elif (
                    part
                    and chunks
                    and chunks[-1]["page"] == page
                    and chunks[-1]["heading"] == heading[:300]
                ):
                    chunks[-1]["text"] += "\n" + part
                if end == len(body):
                    break
                start = max(start + 1, end - overlap)

        for line in lines:
            if len(line) < 100 and (line.isupper() or line[:2].rstrip(".").isdigit()):
                flush()
                section = []
                heading = line
            section.append(line)
        flush()
    if not chunks:
        raise ValueError("No extractable document text")
    if len(chunks) > 10000:
        raise ValueError("Document produces too many chunks")
    return chunks


def vector_client():
    import os

    return QdrantClient(url=os.getenv("QDRANT_URL", "http://localhost:6333"), timeout=30)


def semantic_chunks(pages):
    # Section/page boundaries remain hard boundaries; adjacent meanings guide grouping.
    units = chunk_pages(pages, size=600, overlap=0)
    vectors = embed([item["text"] for item in units])
    result = []
    for index, unit in enumerate(units):
        similarity = sum(a * b for a, b in zip(vectors[index - 1], vectors[index])) if index else 0
        if (
            result
            and result[-1]["page"] == unit["page"]
            and result[-1]["heading"] == unit["heading"]
            and similarity >= 0.55
            and len(result[-1]["text"]) + len(unit["text"]) < 1600
        ):
            result[-1]["text"] += "\n" + unit["text"]
        else:
            result.append(dict(unit))
    return result


def ingest_document(document_id, job_id, force=False):
    doc_id, claim = UUID(str(document_id)), UUID(str(job_id))
    with Session(get_engine()) as session:
        document = session.get(Document, doc_id, with_for_update=True)
        if document is None or document.job_id != claim or document.status != "queued":
            return "superseded"
        document.status = "processing"
        document.error = None
        source = document.source_url
        session.commit()

        data, content_type = download(source)
        checksum = hashlib.sha256(data).hexdigest()
        with session.begin():
            document = session.get(Document, doc_id, with_for_update=True)
            if document.job_id != claim:
                return "superseded"
            if not force and document.checksum == checksum and document.current_version > 0:
                version = session.scalar(
                    select(DocumentVersion).where(
                        DocumentVersion.document_id == doc_id,
                        DocumentVersion.number == document.current_version,
                    )
                )
                count = session.scalar(
                    select(func.count())
                    .select_from(DocumentChunk)
                    .where(DocumentChunk.version_id == version.id)
                )
                client = vector_client()
                indexed = (
                    client.collection_exists(COLLECTION)
                    and client.count(
                        COLLECTION,
                        exact=True,
                        count_filter=models.Filter(
                            must=[
                                models.FieldCondition(
                                    key="version_id", match=models.MatchValue(value=str(version.id))
                                )
                            ]
                        ),
                    ).count
                    == count
                )
                if indexed and count:
                    document.status = "ready"
                    document.ingested_at = datetime.now(UTC)
                    return "unchanged"
        chunks = semantic_chunks(extract_pages(data, content_type))
        vectors = embed([item["text"] for item in chunks])
        # Reuse point IDs when retrying a partially completed vector upload.
        version_id = uuid5(claim, checksum)
        for index, item in enumerate(chunks):
            item["id"] = uuid5(version_id, str(index))
        client = vector_client()
        if not client.collection_exists(COLLECTION):
            client.create_collection(
                COLLECTION,
                vectors_config=models.VectorParams(
                    size=len(vectors[0]), distance=models.Distance.COSINE
                ),
            )
        for start in range(0, len(chunks), 64):
            client.upsert(
                COLLECTION,
                points=[
                    models.PointStruct(
                        id=str(item["id"]),
                        vector=vector,
                        payload={"document_id": str(doc_id), "version_id": str(version_id)},
                    )
                    for item, vector in zip(chunks[start : start + 64], vectors[start : start + 64])
                ],
                wait=True,
            )
        with session.begin():
            document = session.get(Document, doc_id, with_for_update=True)
            if document.job_id != claim:
                return "superseded"
            version = DocumentVersion(
                id=version_id,
                document_id=doc_id,
                number=document.current_version + 1,
                checksum=checksum,
            )
            session.add(version)
            session.flush()
            for index, item in enumerate(chunks):
                session.add(DocumentChunk(version_id=version_id, sequence=index, **item))
            document.current_version = version.number
            document.checksum = checksum
            document.status = "ready"
            document.ingested_at = datetime.now(UTC)
        return "ready"


def record_failure(document_id, job_id, error, *, retry=False):
    with Session(get_engine()) as session, session.begin():
        document = session.get(Document, UUID(str(document_id)), with_for_update=True)
        if (
            not document
            or document.job_id != UUID(str(job_id))
            or document.status not in {"processing", "queued"}
        ):
            return False
        document.status = "queued" if retry else "failed"
        message = f"Ingestion failed ({error}). Check source, OCR, model cache, and Qdrant."
        document.error = None if retry else message
        return True
