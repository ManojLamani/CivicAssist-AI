import hashlib
import io
import ipaddress
import socket
from datetime import UTC, datetime
from html.parser import HTMLParser
from urllib.parse import urlparse
from uuid import UUID, uuid4, uuid5

import fitz
import httpx
from qdrant_client import QdrantClient, models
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
        if tag in {"script", "style", "nav", "footer"}:
            self.skip += 1
        if not self.skip and tag in {"p", "h1", "h2", "h3", "li", "br"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "nav", "footer"} and self.skip:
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
        parser.feed(data.decode("utf-8", errors="replace"))
        return [(None, "".join(parser.parts))]
    raise ValueError("Only PDF and HTML government documents are supported")


def chunk_pages(pages, size=1600, overlap=200):
    chunks = []
    for page, text in pages:
        lines = [" ".join(line.split()) for line in text.splitlines() if line.strip()]
        heading = ""
        section = []

        def flush():
            body = "\n".join(section)
            for start in range(0, len(body), size - overlap):
                part = body[start : start + size].strip()
                if len(part) >= 30:
                    chunks.append({"page": page, "heading": heading[:300], "text": part})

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


def ingest_document(document_id, job_id):
    doc_id, claim = UUID(str(document_id)), UUID(str(job_id))
    with Session(get_engine()) as session:
        document = session.get(Document, doc_id, with_for_update=True)
        if document is None or document.job_id != claim or document.status != "queued":
            return "superseded"
        document.status = "processing"
        document.error = None
        source = document.source_url
        session.commit()
    try:
        data, content_type = download(source)
        checksum = hashlib.sha256(data).hexdigest()
        with Session(get_engine()) as session:
            document = session.get(Document, doc_id, with_for_update=True)
            if document.job_id != claim:
                return "superseded"
            if document.checksum == checksum and document.current_version > 0:
                document.status = "ready"
                document.ingested_at = datetime.now(UTC)
                session.commit()
                return "unchanged"
        chunks = chunk_pages(extract_pages(data, content_type))
        vectors = embed([item["text"] for item in chunks])
        version_id = uuid4()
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
        with Session(get_engine()) as session:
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
            session.commit()
        return "ready"
    except Exception as exc:
        with Session(get_engine()) as session:
            document = session.get(Document, doc_id, with_for_update=True)
            if document and document.job_id == claim:
                document.status = "failed"
                document.error = (
                    f"Ingestion failed ({type(exc).__name__}). "
                    "Check source, OCR, model cache, and Qdrant; then retry."
                )
                session.commit()
        return "failed"
