"""Storage-related endpoints (presigned URLs)."""

from __future__ import annotations

import asyncio
import re
import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import AuthUser, get_current_user, require_scope
from ..config import get_settings
from ..db.models import User
from ..db.session import get_session
from ..db.storage_models import UploadObject
from ..storage import get_storage_provider
from ..storage_access import require_owned_download, upload_prefix, validate_upload_content_type

router = APIRouter()


def sanitize_filename(filename: str) -> str:
    name = filename.strip().split("/")[-1]
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    safe = safe.strip("._-")
    return safe or "upload"


class UploadUrlRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=512, description="Original filename for key generation")
    content_type: str = Field(..., min_length=1, max_length=128, description="MIME type")
    prefix: Optional[str] = Field(default=None, description="Upload label: uploads, uploads/ui, or avatars")
    path_date: Optional[date] = Field(default=None, description="Optional date for path prefix (YYYY-MM-DD)")


class UploadUrlResponse(BaseModel):
    key: str
    url: str
    headers: dict[str, str]


class DownloadUrlRequest(BaseModel):
    key: str


class DownloadUrlResponse(BaseModel):
    key: str
    url: str


@router.post("/upload-url", response_model=UploadUrlResponse)
async def create_upload_url(
    request: UploadUrlRequest,
    user: AuthUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> UploadUrlResponse:
    require_scope(user, "memory:write")
    settings = get_settings()
    validate_upload_content_type(request.content_type, "avatars" if request.prefix == "avatars" else "uploads")

    prefix = upload_prefix(user.id, request.prefix)
    safe_name = sanitize_filename(request.filename)
    if request.path_date:
        prefix = f"{prefix}/{request.path_date:%Y/%m/%d}"
    key = f"{prefix}/{uuid.uuid4()}-{safe_name}"
    storage = get_storage_provider()
    signed = await asyncio.to_thread(
        storage.get_presigned_upload, key, request.content_type, settings.presigned_url_ttl_seconds
    )
    if not signed.get("url"):
        raise HTTPException(status_code=501, detail="Presigned upload URL not implemented for current provider")

    # Local development identities may not have uploaded any source items yet.
    await session.execute(insert(User).values(id=user.id).on_conflict_do_nothing(index_elements=[User.id]))
    session.add(UploadObject(
        storage_key=key,
        user_id=user.id,
        purpose="avatars" if request.prefix == "avatars" else "uploads",
        content_type=request.content_type,
    ))
    await session.commit()

    return UploadUrlResponse(key=key, url=signed["url"], headers=signed.get("headers", {}))


@router.post("/download-url", response_model=DownloadUrlResponse)
async def create_download_url(
    request: DownloadUrlRequest,
    user: AuthUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> DownloadUrlResponse:
    require_scope(user, "memory:read")
    await require_owned_download(session, user.id, request.key)
    settings = get_settings()
    storage = get_storage_provider()

    signed = await asyncio.to_thread(
        storage.get_presigned_download, request.key, settings.presigned_url_ttl_seconds
    )
    if not signed.get("url"):
        raise HTTPException(status_code=404, detail="Unable to sign download URL for key")

    return DownloadUrlResponse(key=request.key, url=signed["url"])
