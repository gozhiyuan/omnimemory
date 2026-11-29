"""Owner-visible processing state and explicit reprocessing."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import writable
from ..auth import get_current_user_id
from ..db.job_models import ProcessingJob
from ..db.models import SourceItem
from ..db.session import get_session
from ..jobs import dispatch_jobs, enqueue_item_job

router = APIRouter()
JobStatus = Literal["queued", "dispatched", "running", "succeeded", "failed", "cancelled"]


class JobOut(BaseModel):
    job_id: UUID
    source_item_id: UUID
    status: JobStatus
    attempts: int
    max_attempts: int
    completed_steps: list[str]
    last_error: str | None
    next_attempt_at: datetime
    created_at: datetime
    finished_at: datetime | None


class JobsResponse(BaseModel):
    jobs: list[JobOut]


def _out(job: ProcessingJob) -> JobOut:
    return JobOut(
        job_id=job.id, source_item_id=job.source_item_id, status=job.status, attempts=job.attempts,
        max_attempts=job.max_attempts, completed_steps=list((job.checkpoint or {}).get("completed_steps") or []),
        last_error=job.last_error, next_attempt_at=job.next_attempt_at, created_at=job.created_at,
        finished_at=job.finished_at,
    )


@router.get("/memory/jobs", response_model=JobsResponse)
async def list_jobs(
    status: JobStatus | None = None,
    source_item_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> JobsResponse:
    statement = select(ProcessingJob).where(ProcessingJob.user_id == user_id)
    if status:
        statement = statement.where(ProcessingJob.status == status)
    if source_item_id:
        statement = statement.where(ProcessingJob.source_item_id == source_item_id)
    rows = await session.execute(statement.order_by(ProcessingJob.created_at.desc()).limit(limit))
    return JobsResponse(jobs=[_out(job) for job in rows.scalars().all()])


@router.post("/timeline/items/{item_id}/reprocess", response_model=JobOut)
async def reprocess_item(
    item_id: UUID,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> JobOut:
    item = (await session.execute(
        select(SourceItem).where(SourceItem.id == item_id, writable(SourceItem, user_id))
    )).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    payload = {
        "item_id": str(item.id), "storage_key": item.storage_key, "item_type": item.item_type,
        "user_id": str(user_id), "content_type": item.content_type,
        "original_filename": item.original_filename, "reprocess_duplicates": True,
    }
    job = await enqueue_item_job(session, user_id, item.id, payload)
    await session.commit()
    await dispatch_jobs(session, [job.id])
    await session.refresh(job)
    return _out(job)
