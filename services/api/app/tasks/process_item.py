"""Primary media processing task implementation."""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Dict
from uuid import UUID

from loguru import logger
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from ..celery_app import celery_app
from ..db.models import ProcessedContext, SourceItem
from .. import jobs
from ..changes import record_change
from ..db.session import isolated_session
from ..integrations.openclaw_sync import get_openclaw_sync
from ..pipeline import run_pipeline
from ..pipeline.utils import parse_iso_datetime
from ..user_settings import fetch_user_settings


async def _sync_openclaw_contexts_for_item(session: AsyncSession, item: SourceItem) -> None:
    """Sync non-episode memory contexts for an item to OpenClaw local memory files."""
    try:
        user_settings = await fetch_user_settings(session, item.user_id)
        openclaw_sync = get_openclaw_sync(user_settings)
        if not openclaw_sync.enabled:
            return

        stmt = select(ProcessedContext).where(
            ProcessedContext.user_id == item.user_id,
            ProcessedContext.is_episode.is_(False),
            ProcessedContext.source_item_ids.contains([item.id]),
        )
        rows = await session.execute(stmt)
        contexts = list(rows.scalars().all())
        synced = 0
        for context in contexts:
            payload = {
                "id": str(context.id),
                "title": context.title,
                "summary": context.summary,
                "keywords": context.keywords or [],
                "context_type": context.context_type,
                "event_time_utc": context.event_time_utc or context.start_time_utc,
            }
            if openclaw_sync.sync_memory_entry(user_id=str(item.user_id), context=payload):
                synced += 1
        if synced:
            logger.info("Synced {} memory context(s) for item {} to OpenClaw", synced, item.id)
    except Exception as exc:
        logger.warning("OpenClaw per-memory sync failed for item {}: {}", item.id, exc)


async def _process_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    try:
        item_id = UUID(str(payload["item_id"]))
    except (KeyError, ValueError) as exc:  # pragma: no cover - validation guard
        raise ValueError("process_item payload missing valid item_id") from exc
    job_id = UUID(str(payload["job_id"])) if payload.get("job_id") else None

    logger.info("Processing item {} job {}", item_id, job_id)

    # Use an isolated engine per task to avoid asyncpg cross-loop/concurrency issues.
    async with isolated_session() as session:
        job = await jobs.start_job(session, job_id) if job_id is not None else None
        if job_id is not None and job is None:
            # Already finished or claimed by another worker: a duplicate delivery.
            return {"status": "skipped", "item_id": str(item_id), "job_id": str(job_id)}

        attempt = job.attempts if job is not None else 0
        item = await session.get(SourceItem, item_id)
        if item is None:
            if job_id is not None:
                await session.rollback()
                return {"status": "skipped", "item_id": str(item_id), "job_id": str(job_id)}
            raise ValueError(f"source item {item_id} not found")

        if payload.get("content_type") and not item.content_type:
            item.content_type = payload["content_type"]
        if payload.get("original_filename") and not item.original_filename:
            item.original_filename = payload["original_filename"]
        if payload.get("captured_at") and not item.captured_at:
            parsed = parse_iso_datetime(payload.get("captured_at"))
            if parsed:
                item.captured_at = parsed

        item.processing_status = "processing"
        item.processing_error = None

        async def on_step_start() -> None:
            if job_id is not None:
                await jobs.require_lease(session, job_id, attempt)

        async def on_step_done(step_name: str) -> None:
            if job_id is not None:
                await jobs.checkpoint(session, job_id, attempt, step_name)

        try:
            await on_step_start()
            await session.flush()
            artifacts = await run_pipeline(
                session, item, payload, on_step_done=on_step_done, on_step_start=on_step_start,
            )
            await on_step_start()
            await _sync_openclaw_contexts_for_item(session, item)
            paused = bool(artifacts.get("budget_paused")) if artifacts is not None else False
            item.processing_status = "paused" if paused else "completed"
            item.processing_error = "Monthly AI budget reached; analysis resumes when budget allows" if paused else None
            item.processed_at = datetime.utcnow()
            await record_change(session, item.user_id, "source_item", item.id, "processed")
            if job_id is None:
                await session.commit()
            else:
                await jobs.finish_job(session, job_id, attempt)
        except jobs.LostJobLease:
            await session.rollback()
            return {"status": "skipped", "item_id": str(item_id), "job_id": str(job_id)}
        except Exception as exc:
            await session.rollback()
            try:
                await on_step_start()
                item = await session.get(SourceItem, item_id)
                if item is None:
                    return {"status": "skipped", "item_id": str(item_id), "job_id": str(job_id)}
                item.processing_status = "failed"
                item.processing_error = str(exc)
                if job_id is None:
                    await session.commit()
                else:
                    await jobs.finish_job(session, job_id, attempt, error=str(exc) or exc.__class__.__name__)
            except jobs.LostJobLease:
                await session.rollback()
                return {"status": "skipped", "item_id": str(item_id), "job_id": str(job_id)}
            logger.exception("Processing failed for item {}", item_id)
            if job_id is None:
                raise
            return {"status": "failed", "item_id": str(item_id), "job_id": str(job_id)}

    return {
        "status": "completed",
        "item_id": str(item_id),
        "processed_at": datetime.utcnow().isoformat(),
    }


@celery_app.task(name="pipeline.process_item", bind=True)
def process_item(self, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Process an uploaded item into derived artifacts."""

    try:
        return asyncio.run(_process_payload(payload))
    except SQLAlchemyError as exc:  # pragma: no cover - unexpected database errors
        logger.exception("Database error while processing item: {}", exc)
        raise
    except Exception as exc:  # pragma: no cover - propagate to retry logic
        logger.exception("Unhandled exception in process_item: {}", exc)
        raise
