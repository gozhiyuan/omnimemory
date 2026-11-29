"""Durable processing jobs: an outbox in Postgres, delivered through Celery.

Lifecycle: ``queued`` -> ``dispatched`` (message sent) -> ``running`` ->
``succeeded`` | ``queued`` (retry with backoff) | ``failed`` (attempts used).
The dispatcher (beat, every 30 s) re-sends queued work, re-sends dispatched
work whose message was apparently lost, and re-queues running work whose
worker stopped heart-beating. Paid pipeline stages already reuse stored
artifacts by input fingerprint, so re-running a job does not pay twice.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from loguru import logger
from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .celery_app import celery_app
from .db.job_models import ACTIVE_STATUSES, ProcessingJob

TASK_NAME = "pipeline.process_item"
DISPATCH_TIMEOUT = timedelta(minutes=30)
HEARTBEAT_TIMEOUT = timedelta(minutes=30)
BASE_BACKOFF = timedelta(seconds=30)
MAX_BACKOFF = timedelta(hours=1)


def _now() -> datetime:
    return datetime.now(UTC)


async def enqueue_item_job(
    session: AsyncSession,
    user_id: UUID,
    source_item_id: UUID,
    payload: dict[str, Any],
    *,
    max_attempts: int = 5,
) -> ProcessingJob:
    """Add a job in the caller's transaction; reuse an active job for the item."""
    existing = await session.execute(select(ProcessingJob).where(
        ProcessingJob.source_item_id == source_item_id,
        ProcessingJob.job_type == "process_item",
        ProcessingJob.status.in_(ACTIVE_STATUSES),
    ))
    job = existing.scalar_one_or_none()
    if job is not None:
        return job
    job = ProcessingJob(
        user_id=user_id, source_item_id=source_item_id, payload=dict(payload),
        max_attempts=max_attempts, status="queued", attempts=0, checkpoint={},
        next_attempt_at=_now(),
    )
    session.add(job)
    await session.flush()
    job.payload = {**job.payload, "job_id": str(job.id)}
    return job


async def _send(session: AsyncSession, job: ProcessingJob) -> bool:
    try:
        celery_app.send_task(TASK_NAME, args=[{**job.payload, "job_id": str(job.id)}])
    except Exception as exc:  # broker down: the row stays queued for the dispatcher
        logger.warning("Job {} dispatch deferred: {}", job.id, exc)
        return False
    job.status, job.dispatched_at, job.updated_at = "dispatched", _now(), _now()
    return True


async def dispatch_jobs(session: AsyncSession, job_ids: list[UUID]) -> int:
    """Best-effort immediate dispatch after the creating transaction committed."""
    sent = 0
    for job_id in job_ids:
        job = (await session.execute(
            select(ProcessingJob).where(ProcessingJob.id == job_id, ProcessingJob.status == "queued")
            .with_for_update(skip_locked=True)
        )).scalar_one_or_none()
        if job is not None and await _send(session, job):
            sent += 1
    await session.commit()
    return sent


async def recover_stale(session: AsyncSession) -> int:
    """Re-queue running jobs whose worker stopped heart-beating."""
    result = await session.execute(
        update(ProcessingJob)
        .where(ProcessingJob.status == "running", ProcessingJob.heartbeat_at < _now() - HEARTBEAT_TIMEOUT)
        .values(status="queued", next_attempt_at=_now(), updated_at=_now(),
                last_error="worker stopped responding; re-queued")
    )
    await session.commit()
    return result.rowcount or 0


async def dispatch_pending(session: AsyncSession, limit: int = 100) -> int:
    """Send ready queued jobs and re-send dispatched jobs whose message was lost."""
    now = _now()
    rows = await session.execute(
        select(ProcessingJob)
        .where(or_(
            and_(ProcessingJob.status == "queued", ProcessingJob.next_attempt_at <= now),
            and_(ProcessingJob.status == "dispatched", ProcessingJob.dispatched_at < now - DISPATCH_TIMEOUT),
        ))
        .order_by(ProcessingJob.next_attempt_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    sent = 0
    for job in rows.scalars().all():
        if await _send(session, job):
            sent += 1
    await session.commit()
    return sent


async def start_job(session: AsyncSession, job_id: UUID) -> ProcessingJob | None:
    """Claim a job for this worker; None if it is finished or claimed elsewhere."""
    job = (await session.execute(
        select(ProcessingJob).where(ProcessingJob.id == job_id).with_for_update(skip_locked=True)
    )).scalar_one_or_none()
    if job is None or job.status not in ("queued", "dispatched"):
        await session.rollback()
        return None
    now = _now()
    job.status, job.attempts = "running", job.attempts + 1
    job.started_at = job.heartbeat_at = job.updated_at = now
    await session.commit()
    return job


async def checkpoint(session: AsyncSession, job_id: UUID, step_name: str) -> None:
    """Record a completed stage and refresh the heartbeat (caller commits)."""
    job = await session.get(ProcessingJob, job_id)
    if job is None:
        return
    done = list((job.checkpoint or {}).get("completed_steps") or [])
    if step_name not in done:
        done.append(step_name)
    job.checkpoint = {**(job.checkpoint or {}), "completed_steps": done}
    job.heartbeat_at = job.updated_at = _now()


async def finish_job(session: AsyncSession, job_id: UUID, *, error: str | None = None) -> ProcessingJob | None:
    job = await session.get(ProcessingJob, job_id)
    if job is None:
        return None
    now = _now()
    job.updated_at = now
    if error is None:
        job.status, job.finished_at, job.last_error = "succeeded", now, None
    elif job.attempts >= job.max_attempts:
        job.status, job.finished_at, job.last_error = "failed", now, error[:4000]
    else:
        delay = min(BASE_BACKOFF * (2 ** (job.attempts - 1)), MAX_BACKOFF)
        job.status, job.next_attempt_at, job.last_error = "queued", now + delay, error[:4000]
    await session.commit()
    return job


async def enqueue_and_dispatch(
    session: AsyncSession, user_id: UUID, source_item_id: UUID, payload: dict[str, Any]
) -> ProcessingJob:
    """For callers whose item is already committed (sync tasks, backfills)."""
    job = await enqueue_item_job(session, user_id, source_item_id, payload)
    await session.commit()
    await dispatch_jobs(session, [job.id])
    return job
