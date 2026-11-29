"""Upload orchestration endpoints."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import writable
from ..auth import AuthUser, get_current_user, require_scope
from ..changes import lock_owner, record_change
from ..capabilities import validate_media_input
from ..config import get_settings
from ..db.models import SourceItem, User
from ..db.session import get_session
from ..db.job_models import ProcessingJob
from ..db.storage_models import UploadObject
from ..storage_access import require_owned_ingest
from ..jobs import dispatch_jobs, enqueue_item_job

router = APIRouter()


class ItemType(str, Enum):
    photo = "photo"
    video = "video"
    audio = "audio"
    document = "document"


class IngestRequest(BaseModel):
    storage_key: str = Field(..., description="Key/path in object storage")
    item_type: ItemType = Field(..., description="Asset type")
    user_id: Optional[UUID] = Field(default=None, description="Owner identifier")
    provider: Optional[str] = Field(default="upload", description="Source provider name")
    external_id: Optional[str] = Field(default=None, description="Source provider item id")
    captured_at: Optional[datetime] = Field(default=None, description="Original capture timestamp")
    content_type: Optional[str] = Field(default=None, description="MIME type of the asset")
    original_filename: Optional[str] = Field(default=None, description="Original filename if available")
    size_bytes: Optional[int] = Field(default=None, ge=1, description="Asset size in bytes")
    duration_sec: Optional[float] = Field(default=None, ge=0, description="Duration in seconds")
    client_tz_offset_minutes: Optional[int] = Field(
        default=None,
        description="Client timezone offset in minutes (Date.getTimezoneOffset)",
    )
    event_time_window_start: Optional[datetime] = Field(
        default=None,
        description="Optional window start for manual time overrides",
    )
    event_time_window_end: Optional[datetime] = Field(
        default=None,
        description="Optional window end for manual time overrides",
    )
    reprocess_duplicates: Optional[bool] = Field(
        default=None,
        description="Re-run expensive steps even if the item is a duplicate",
    )
    event_time_override: Optional[bool] = Field(
        default=None,
        description="Use the provided captured_at as the event time even if metadata exists",
    )


class IngestResponse(BaseModel):
    item_id: str
    task_id: str
    status: str = "queued"

class BatchIngestRequest(BaseModel):
    items: list[IngestRequest] = Field(default_factory=list, min_length=1)


class BatchIngestItemResponse(BaseModel):
    index: int
    status: str
    item_id: Optional[str] = None
    task_id: Optional[str] = None
    error: Optional[str] = None


class BatchIngestResponse(BaseModel):
    batch_id: str
    accepted: int
    failed: int
    results: list[BatchIngestItemResponse]


def _validate_ingest_request(request: IngestRequest, settings) -> Optional[tuple[int, str]]:
    try:
        validate_media_input(request.item_type.value, request.content_type)
    except HTTPException as exc:
        return exc.status_code, exc.detail
    if request.size_bytes is not None and request.size_bytes > settings.media_max_bytes:
        return 413, f"File exceeds max size of {settings.media_max_bytes} bytes"
    if request.duration_sec is not None:
        if request.item_type == ItemType.video and request.duration_sec > settings.video_max_duration_sec:
            return 400, f"Video exceeds max duration of {settings.video_max_duration_sec} seconds"
        if request.item_type == ItemType.audio and request.duration_sec > settings.audio_max_duration_sec:
            return 400, f"Audio exceeds max duration of {settings.audio_max_duration_sec} seconds"
    return None


def _resolve_event_time(request: IngestRequest, provider: str) -> tuple[str, float]:
    event_time_source = "provider" if provider != "upload" else "client"
    event_time_confidence = 0.85 if provider != "upload" else 0.7
    if not request.captured_at:
        event_time_source = "server"
        event_time_confidence = 0.4
    elif request.event_time_override:
        event_time_source = "manual"
        event_time_confidence = 0.95
    return event_time_source, event_time_confidence


def _build_payload(request: IngestRequest, item_id: UUID, user_id: UUID) -> dict:
    payload = {
        "item_id": str(item_id),
        "storage_key": request.storage_key,
        "item_type": request.item_type.value,
        "user_id": str(user_id),
        "captured_at": request.captured_at.isoformat() if request.captured_at else None,
        "content_type": request.content_type,
        "original_filename": request.original_filename,
        "size_bytes": request.size_bytes,
        "duration_sec": request.duration_sec,
    }
    if request.client_tz_offset_minutes is not None:
        payload["client_tz_offset_minutes"] = request.client_tz_offset_minutes
    if request.event_time_window_start:
        payload["event_time_window_start"] = request.event_time_window_start.isoformat()
    if request.event_time_window_end:
        payload["event_time_window_end"] = request.event_time_window_end.isoformat()
    if request.reprocess_duplicates is not None:
        payload["reprocess_duplicates"] = request.reprocess_duplicates
    if request.event_time_override is not None:
        payload["event_time_override"] = request.event_time_override
    return payload


async def _already_ingested(session: AsyncSession, user_id: UUID, storage_key: str) -> tuple[str, str] | None:
    """A retried ingest of the same object returns the original item, not a copy."""
    existing = (await session.execute(
        select(SourceItem.id).where(writable(SourceItem, user_id), SourceItem.storage_key == storage_key).limit(1)
    )).scalar_one_or_none()
    if not isinstance(existing, UUID):
        return None
    job_id = (await session.execute(
        select(ProcessingJob.id).where(ProcessingJob.source_item_id == existing)
        .order_by(ProcessingJob.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    return str(existing), str(job_id) if job_id else ""


@router.post("/ingest", response_model=IngestResponse)
async def ingest_item(
    request: IngestRequest,
    user: AuthUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> IngestResponse:
    """Persist the source item and enqueue processing."""

    require_scope(user, "memory:write")
    user_id = user.id
    settings = get_settings()
    validation_error = _validate_ingest_request(request, settings)
    if validation_error:
        status_code, detail = validation_error
        raise HTTPException(status_code=status_code, detail=detail)
    # Both tabs can submit after finishing the same multipart session. Serialize
    # the ownership and replay checks with creation of the first source item.
    await lock_owner(session, user_id)
    await require_owned_ingest(session, user_id, request.storage_key, request.user_id)
    duplicate = await _already_ingested(session, user_id, request.storage_key)
    if duplicate is not None:
        return IngestResponse(item_id=duplicate[0], task_id=duplicate[1], status="duplicate")

    user = await session.get(User, user_id)
    if user is None:
        user = User(id=user_id)
        session.add(user)

    item_id = uuid4()
    provider = request.provider or "upload"
    event_time_source, event_time_confidence = _resolve_event_time(request, provider)
    source_item = SourceItem(
        id=item_id,
        user_id=user_id,
        provider=provider,
        external_id=request.external_id,
        storage_key=request.storage_key,
        item_type=request.item_type.value,
        captured_at=request.captured_at,
        event_time_utc=request.captured_at,
        event_time_source=event_time_source,
        event_time_confidence=event_time_confidence,
        content_type=request.content_type,
        original_filename=request.original_filename,
        processing_status="pending",
    )
    session.add(source_item)
    # The persisted source replaces the temporary upload ownership record.
    # A later source deletion must not leave a reservation that restores access.
    await session.execute(delete(UploadObject).where(
        UploadObject.storage_key == request.storage_key,
        UploadObject.user_id == user_id,
    ))
    payload = _build_payload(request, item_id, user_id)
    # The job commits with the item, so processing cannot be lost if the
    # broker is down; the dispatcher sends it later.
    job = await enqueue_item_job(session, user_id, item_id, payload)
    await record_change(session, user_id, "source_item", item_id, "created")
    await session.commit()
    await dispatch_jobs(session, [job.id])

    return IngestResponse(item_id=str(item_id), task_id=str(job.id))


@router.post("/ingest/batch", response_model=BatchIngestResponse)
async def ingest_batch(
    request: BatchIngestRequest,
    user: AuthUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> BatchIngestResponse:
    """Persist source items in bulk and enqueue processing per item."""

    require_scope(user, "memory:write")
    user_id = user.id
    settings = get_settings()
    if not request.items:
        raise HTTPException(status_code=400, detail="Batch payload must include at least one item")
    if len(request.items) > settings.ingest_batch_limit:
        raise HTTPException(
            status_code=413,
            detail=f"Batch exceeds max size of {settings.ingest_batch_limit} items",
        )

    results: list[Optional[BatchIngestItemResponse]] = [None] * len(request.items)
    valid_entries: list[tuple[int, IngestRequest]] = []
    for index, item in enumerate(request.items):
        error = _validate_ingest_request(item, settings)
        if error:
            _, detail = error
            results[index] = BatchIngestItemResponse(index=index, status="rejected", error=detail)
            continue
        try:
            await require_owned_ingest(session, user_id, item.storage_key, item.user_id)
        except HTTPException as exc:
            results[index] = BatchIngestItemResponse(index=index, status="rejected", error=exc.detail)
            continue
        duplicate = await _already_ingested(session, user_id, item.storage_key)
        if duplicate is not None:
            results[index] = BatchIngestItemResponse(
                index=index, status="duplicate", item_id=duplicate[0], task_id=duplicate[1] or None,
            )
            continue
        valid_entries.append((index, item))

    source_items: list[SourceItem] = []
    if valid_entries:
        existing_user = await session.get(User, user_id)
        if existing_user is None:
            session.add(User(id=user_id))

        for _, item in valid_entries:
            item_id = uuid4()
            provider = item.provider or "upload"
            event_time_source, event_time_confidence = _resolve_event_time(item, provider)
            source_items.append(
                SourceItem(
                    id=item_id,
                    user_id=user_id,
                    provider=provider,
                    external_id=item.external_id,
                    storage_key=item.storage_key,
                    item_type=item.item_type.value,
                    captured_at=item.captured_at,
                    event_time_utc=item.captured_at,
                    event_time_source=event_time_source,
                    event_time_confidence=event_time_confidence,
                    content_type=item.content_type,
                    original_filename=item.original_filename,
                    processing_status="pending",
                )
            )
        session.add_all(source_items)
        await session.execute(delete(UploadObject).where(
            UploadObject.storage_key.in_([item.storage_key for _, item in valid_entries]),
            UploadObject.user_id == user_id,
        ))
        queued_jobs = []
        for (index, item), source_item in zip(valid_entries, source_items):
            payload = _build_payload(item, source_item.id, user_id)
            queued_jobs.append((index, source_item, await enqueue_item_job(session, user_id, source_item.id, payload)))
            await record_change(session, user_id, "source_item", source_item.id, "created")
        await session.commit()
        await dispatch_jobs(session, [job.id for _, _, job in queued_jobs])

        for index, source_item, job in queued_jobs:
            results[index] = BatchIngestItemResponse(
                index=index,
                status="queued",
                item_id=str(source_item.id),
                task_id=str(job.id),
            )

    finalized = [entry for entry in results if entry is not None]
    accepted = sum(1 for entry in finalized if entry.status in {"queued", "duplicate"})
    failed = len(finalized) - accepted

    return BatchIngestResponse(
        batch_id=str(uuid4()),
        accepted=accepted,
        failed=failed,
        results=finalized,
    )
