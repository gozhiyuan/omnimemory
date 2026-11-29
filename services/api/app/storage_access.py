"""Object-key validation and database-backed storage authorization."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import literal, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .access import readable, writable
from .db.models import ChatAttachment, DerivedArtifact, SourceItem
from .db.storage_models import UploadObject


def validate_object_key(key: str) -> None:
    """Reject ambiguous paths and remote URLs before reaching a storage provider."""
    if (
        not key
        or len(key) > 2048
        or any(ord(char) < 32 or ord(char) == 127 for char in key)
        or any(char in key for char in "\\%?#:")
        or any(part in {"", ".", ".."} for part in key.split("/"))
    ):
        raise HTTPException(status_code=422, detail="Invalid storage object key")


def upload_prefix(user_id: UUID, requested_prefix: str | None = None) -> str:
    """Keep client labels beneath a server-controlled per-user namespace."""
    prefix = requested_prefix or "uploads"
    if prefix not in {"uploads", "uploads/ui", "avatars"}:
        raise HTTPException(status_code=422, detail="Unsupported upload prefix")
    return f"users/{user_id}/{prefix}"


async def require_owned_download(
    session: AsyncSession, user_id: UUID, key: str
) -> None:
    """Authorize a recorded object; a plausible key prefix never grants access."""
    validate_object_key(key)
    source = select(SourceItem.id).where(
        readable(SourceItem, user_id),
        SourceItem.storage_key == key,
    ).exists()
    artifact_key = or_(
        DerivedArtifact.storage_key == key,
        DerivedArtifact.payload["storage_key"].astext == key,
        DerivedArtifact.payload["poster"]["storage_key"].astext == key,
        DerivedArtifact.payload.contains({"frames": [{"storage_key": key}]}),
    )
    artifact = select(DerivedArtifact.id).join(
        SourceItem, SourceItem.id == DerivedArtifact.source_item_id
    ).where(
        readable(DerivedArtifact, user_id),
        readable(SourceItem, user_id),
        artifact_key,
    ).exists()
    attachment = select(ChatAttachment.id).where(
        ChatAttachment.user_id == user_id,
        ChatAttachment.storage_key == key,
    ).exists()
    upload = select(UploadObject.storage_key).where(
        UploadObject.user_id == user_id,
        UploadObject.storage_key == key,
    ).exists()
    result = await session.execute(select(literal(True)).where(or_(source, artifact, attachment, upload)))
    if result.scalar_one_or_none() is not True:
        raise HTTPException(status_code=404, detail="Storage object not found")


async def require_owned_ingest(
    session: AsyncSession,
    user_id: UUID,
    key: str,
    requested_user_id: UUID | None = None,
) -> None:
    """Only new private uploads or an existing owned original may be ingested."""
    validate_object_key(key)
    if requested_user_id is not None and requested_user_id != user_id:
        raise HTTPException(status_code=403, detail="Cannot ingest for another user")
    upload = select(UploadObject.storage_key).where(
        UploadObject.user_id == user_id,
        UploadObject.storage_key == key,
        UploadObject.purpose == "uploads",
    ).exists()
    source = select(SourceItem.id).where(
        writable(SourceItem, user_id),
        SourceItem.storage_key == key,
    ).exists()
    result = await session.execute(
        select(literal(True)).where(or_(upload, source))
    )
    if result.scalar_one_or_none() is not True:
        raise HTTPException(status_code=404, detail="Storage object not found")


_BLOCKED_TYPES = {"image/svg+xml", "application/xhtml+xml", "text/html", "application/javascript", "text/javascript"}
_MEDIA_PREFIXES = ("image/", "video/", "audio/")
_DOCUMENT_TYPES = {"application/pdf", "text/plain", "text/markdown"}


def validate_upload_content_type(content_type: str, purpose: str) -> None:
    """Only media and plain documents: active content could run on the app origin."""
    base = (content_type or "").split(";", 1)[0].strip().lower()
    allowed = (
        base not in _BLOCKED_TYPES
        and "/" in base and base.split("/", 1)[1] != ""
        and (base.startswith(_MEDIA_PREFIXES) or (purpose != "avatars" and base in _DOCUMENT_TYPES))
        and (purpose != "avatars" or base.startswith("image/"))
    )
    if not allowed:
        raise HTTPException(status_code=422, detail="Unsupported content type for upload")
