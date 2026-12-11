import io
import os
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import func, select
from starlette.concurrency import run_in_threadpool

from app.auth import Database
from app.community import CurrentUser, accessible_complaint
from app.community_models import Attachment, AuditEvent

router = APIRouter(prefix="/api/v1/complaints", tags=["private evidence"])
MAX_BYTES = 8 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = 12_000_000


def s3_client():
    import boto3

    return boto3.client(
        "s3",
        endpoint_url=os.getenv("S3_ENDPOINT_URL") or None,
        aws_access_key_id=os.getenv("S3_ACCESS_KEY_ID") or None,
        aws_secret_access_key=os.getenv("S3_SECRET_ACCESS_KEY") or None,
        region_name=os.getenv("S3_REGION", "ap-south-1"),
    )


def storage(key: str, data: bytes | None = None):
    bucket = os.getenv("S3_BUCKET") if os.getenv("STORAGE_BACKEND", "local") == "s3" else None
    if os.getenv("STORAGE_BACKEND", "local") == "s3" and not bucket:
        raise RuntimeError("S3 bucket is not configured")
    if bucket:
        client = s3_client()
        if data is not None:
            client.put_object(Bucket=bucket, Key=key, Body=data, ContentType="image/jpeg")
            return None
        return client.get_object(Bucket=bucket, Key=key)["Body"].read(MAX_BYTES + 1)
    root = Path(
        os.getenv("STORAGE_ROOT", str(Path(__file__).resolve().parents[1] / ".data" / "uploads"))
    )
    root.mkdir(parents=True, exist_ok=True)
    path = root / key
    if data is not None:
        path.write_bytes(data)
        return None
    return path.read_bytes()


def remove_storage(key):
    if os.getenv("STORAGE_BACKEND", "local") == "s3":
        s3_client().delete_object(Bucket=os.environ["S3_BUCKET"], Key=key)
    else:
        root = Path(
            os.getenv(
                "STORAGE_ROOT", str(Path(__file__).resolve().parents[1] / ".data" / "uploads")
            )
        )
        (root / key).unlink(missing_ok=True)


def clean_image(data: bytes) -> bytes:
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(413, "Photographs must be 8 MB or smaller")
    try:
        with Image.open(io.BytesIO(data)) as original:
            if original.width * original.height > 12_000_000:
                raise HTTPException(422, "Photograph exceeds 12 megapixels")
            if original.format not in {"JPEG", "PNG", "WEBP"}:
                raise HTTPException(422, "Use a JPEG, PNG, or WebP photograph")
            image = ImageOps.exif_transpose(original)
            image.thumbnail((2400, 2400))
            output = io.BytesIO()
            image.convert("RGB").save(output, format="JPEG", quality=85)
            return output.getvalue()
    except (
        UnidentifiedImageError,
        OSError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ) as exc:
        raise HTTPException(422, "Invalid or oversized photograph") from exc


@router.post("/{complaint_id}/attachments", status_code=201)
async def upload(
    complaint_id: UUID,
    session: Database,
    user: CurrentUser,
    purpose: Literal["evidence", "resolution"] = Query(),
    file: UploadFile = File(),
):
    complaint = accessible_complaint(session, complaint_id, user, lock=True)
    if (purpose == "evidence" and user.role_name != "citizen") or (
        purpose == "resolution" and user.role_name not in {"administrator", "department_operator"}
    ):
        raise HTTPException(403, "Evidence type is not available to this account")
    count = session.scalar(
        select(func.count())
        .select_from(Attachment)
        .where(Attachment.complaint_id == complaint.id, Attachment.purpose == purpose)
    )
    if count >= 5:
        raise HTTPException(409, "At most five photographs per evidence type")
    data = await run_in_threadpool(clean_image, await file.read(MAX_BYTES + 1))
    key = f"{uuid4().hex}.jpg"
    try:
        await run_in_threadpool(storage, key, data)
    except Exception as exc:
        raise HTTPException(503, "Evidence storage is unavailable") from exc
    item = Attachment(
        complaint_id=complaint.id,
        uploader_id=user.id,
        purpose=purpose,
        storage_key=key,
        content_type="image/jpeg",
        size=len(data),
    )
    session.add(item)
    session.add(
        AuditEvent(
            actor_id=user.id,
            action=f"evidence.{purpose}",
            subject_id=complaint.id,
            detail="Private photograph uploaded; metadata removed.",
        )
    )
    try:
        session.commit()
    except Exception:
        session.rollback()
        await run_in_threadpool(remove_storage, key)
        raise
    return {"id": item.id, "purpose": item.purpose, "created_at": item.created_at}


@router.get("/{complaint_id}/attachments")
def list_evidence(complaint_id: UUID, session: Database, user: CurrentUser):
    accessible_complaint(session, complaint_id, user)
    rows = session.scalars(
        select(Attachment)
        .where(Attachment.complaint_id == complaint_id)
        .order_by(Attachment.created_at, Attachment.id)
    ).all()
    return [{"id": row.id, "purpose": row.purpose, "created_at": row.created_at} for row in rows]


@router.get("/{complaint_id}/attachments/{attachment_id}")
def read_evidence(complaint_id: UUID, attachment_id: UUID, session: Database, user: CurrentUser):
    accessible_complaint(session, complaint_id, user)
    item = session.get(Attachment, attachment_id)
    if item is None or item.complaint_id != complaint_id:
        raise HTTPException(404, "Photograph not found")
    try:
        data = storage(item.storage_key)
    except Exception as exc:
        raise HTTPException(503, "Evidence storage is unavailable") from exc
    return Response(
        data,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline; filename=evidence.jpg",
        },
    )
