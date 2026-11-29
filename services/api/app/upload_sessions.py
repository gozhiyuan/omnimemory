"""Resumable multipart uploads for large phone media (ING-01/02).

A session reserves an owner-scoped object key and an S3 multipart upload.
Clients request presigned part URLs, may disconnect at any point, and ask the
session which parts the store already holds before resuming. Completion
verifies the assembled size and registers the key in ``upload_objects`` so the
normal ingest path (with its ownership checks) applies unchanged.
"""

from __future__ import annotations

import asyncio
import math
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException
from loguru import logger
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .db.models import User
from .db.storage_models import UploadObject
from .db.upload_session_models import UploadSession
from .storage import get_storage_provider
from .storage_access import upload_prefix

MIN_PART_SIZE = 8 * 1024 * 1024
MAX_PARTS = 10_000
MAX_SIZE_BYTES = 50 * 1024 ** 3
SESSION_TTL = timedelta(hours=24)
PART_URL_TTL_SECONDS = 3600
MAX_URLS_PER_REQUEST = 100


def _now() -> datetime:
    return datetime.now(UTC)


def _require_multipart(storage) -> None:
    if not hasattr(storage, "create_multipart"):
        raise HTTPException(status_code=501, detail="Resumable uploads require S3-compatible storage")


def part_size_for(size_bytes: int) -> int:
    return max(MIN_PART_SIZE, math.ceil(size_bytes / MAX_PARTS))


def total_parts(upload: UploadSession) -> int:
    return max(1, math.ceil(upload.size_bytes / upload.part_size))


async def create_session(
    session: AsyncSession, user_id: UUID, *, idempotency_key: str, filename: str,
    content_type: str, size_bytes: int, safe_name: str,
) -> UploadSession:
    if size_bytes > MAX_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="File exceeds the resumable upload limit")
    existing = (await session.execute(select(UploadSession).where(
        UploadSession.user_id == user_id, UploadSession.idempotency_key == idempotency_key,
    ).with_for_update())).scalar_one_or_none()
    if existing is not None:
        if (existing.filename, existing.content_type, existing.size_bytes) != (filename, content_type, size_bytes):
            raise HTTPException(status_code=409, detail="Idempotency key was already used for a different file")
        if existing.status == "completed" or (existing.status == "active" and existing.expires_at > _now()):
            return existing

    storage = get_storage_provider()
    _require_multipart(storage)
    key = f"{upload_prefix(user_id)}/{uuid4()}-{safe_name}"
    if existing is not None and existing.status == "active":
        await asyncio.to_thread(storage.abort_multipart, existing.storage_key, existing.provider_upload_id)
    upload_id = await asyncio.to_thread(storage.create_multipart, key, content_type)
    if existing is not None:
        # Keep the caller's stable identity when starting over after expiry or cancellation.
        existing.storage_key, existing.provider_upload_id = key, upload_id
        existing.status, existing.expires_at = "active", _now() + SESSION_TTL
        await session.commit()
        return existing
    await session.execute(insert(User).values(id=user_id).on_conflict_do_nothing(index_elements=[User.id]))
    upload = UploadSession(
        user_id=user_id, idempotency_key=idempotency_key, storage_key=key, provider_upload_id=upload_id,
        filename=filename, content_type=content_type, size_bytes=size_bytes,
        part_size=part_size_for(size_bytes), status="active", expires_at=_now() + SESSION_TTL,
    )
    session.add(upload)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        await asyncio.to_thread(storage.abort_multipart, key, upload_id)
        return await create_session(
            session, user_id, idempotency_key=idempotency_key, filename=filename,
            content_type=content_type, size_bytes=size_bytes, safe_name=safe_name,
        )
    return upload


async def get_owned(
    session: AsyncSession, user_id: UUID, session_id: UUID, *, lock: bool = False,
) -> UploadSession:
    upload = await session.get(UploadSession, session_id, with_for_update=lock)
    if upload is None or upload.user_id != user_id:
        raise HTTPException(status_code=404, detail="Upload session not found")
    if upload.status == "active" and upload.expires_at <= _now():
        raise HTTPException(status_code=410, detail="Upload session expired; start a new one")
    return upload


def _require_active(upload: UploadSession) -> None:
    if upload.status != "active":
        raise HTTPException(status_code=409, detail=f"Upload session is {upload.status}")


async def uploaded_parts(upload: UploadSession) -> list[dict[str, Any]]:
    if upload.status != "active":
        return []
    storage = get_storage_provider()
    return await asyncio.to_thread(storage.list_parts, upload.storage_key, upload.provider_upload_id)


async def presign_parts(upload: UploadSession, part_numbers: list[int]) -> dict[str, str]:
    _require_active(upload)
    if not part_numbers or len(part_numbers) > MAX_URLS_PER_REQUEST:
        raise HTTPException(status_code=422, detail=f"Request between 1 and {MAX_URLS_PER_REQUEST} parts")
    limit = total_parts(upload)
    if any(number < 1 or number > limit for number in part_numbers):
        raise HTTPException(status_code=422, detail=f"Part numbers must be between 1 and {limit}")
    storage = get_storage_provider()
    urls = {}
    for number in sorted(set(part_numbers)):
        urls[str(number)] = await asyncio.to_thread(
            storage.presign_part, upload.storage_key, upload.provider_upload_id, number, PART_URL_TTL_SECONDS
        )
    return urls


async def complete(session: AsyncSession, upload: UploadSession, parts: list[dict[str, Any]]) -> UploadSession:
    if upload.status == "completed":
        return upload
    _require_active(upload)
    storage = get_storage_provider()
    if not parts:
        # Clients that lost their ETags can complete from the store's own list.
        parts = await asyncio.to_thread(storage.list_parts, upload.storage_key, upload.provider_upload_id)
    numbers = [p["part_number"] for p in parts]
    if sorted(numbers) != list(range(1, total_parts(upload) + 1)):
        raise HTTPException(status_code=409, detail="Upload is missing parts; resume before completing")
    try:
        await asyncio.to_thread(storage.complete_multipart, upload.storage_key, upload.provider_upload_id, parts)
    except Exception as exc:
        logger.warning("Multipart completion failed for {}: {}", upload.id, exc)
        raise HTTPException(status_code=409, detail="The store rejected the uploaded parts") from exc
    size = await asyncio.to_thread(storage.object_size, upload.storage_key)
    if size != upload.size_bytes:
        await asyncio.to_thread(storage.delete, upload.storage_key)
        upload.status = "aborted"
        await session.commit()
        raise HTTPException(status_code=409, detail="Uploaded size does not match the declared size")
    upload.status, upload.completed_at = "completed", _now()
    session.add(UploadObject(
        storage_key=upload.storage_key, user_id=upload.user_id, purpose="uploads", content_type=upload.content_type,
    ))
    await session.commit()
    return upload


async def abort(session: AsyncSession, upload: UploadSession, *, status: str = "aborted") -> UploadSession:
    if upload.status != "active":
        return upload
    storage = get_storage_provider()
    await asyncio.to_thread(storage.abort_multipart, upload.storage_key, upload.provider_upload_id)
    upload.status = status
    await session.commit()
    return upload


async def abort_expired(session: AsyncSession, limit: int = 200) -> int:
    rows = await session.execute(
        select(UploadSession)
        .where(UploadSession.status == "active", UploadSession.expires_at <= _now())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    count = 0
    for upload in rows.scalars().all():
        try:
            await abort(session, upload, status="expired")
            count += 1
        except Exception as exc:  # keep cleaning the rest
            logger.warning("Could not abort expired upload {}: {}", upload.id, exc)
    return count
