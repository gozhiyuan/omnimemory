"""Day evidence bundles with honest coverage (API-01, QUAL-01).

A bundle is evidence for an assistant to cite, not a finished diary. It
lists every readable source for the local day, its descriptions labeled by
origin, the selected text saved for that day, and coverage: processing
states, what is still unanalyzed, the span of known event times, and a
change cursor so the assistant can later ask what changed. Coverage never
claims completeness; only uploaded records with known event times appear.
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .access import readable
from .db.change_models import MemoryChange
from .db.models import ProcessedContext, SourceItem
from .db.text_memory_models import TextMemory

MAX_SOURCES = 300
MAX_TEXT = 100


def _origin(context: ProcessedContext) -> str:
    return "corrected_by_owner" if (context.processor_versions or {}).get("edited_by_user") else "machine_generated"


async def build_day_bundle(session: AsyncSession, user_id: UUID, day: date, timezone_name: str) -> dict[str, Any]:
    tz = ZoneInfo(timezone_name)
    start = datetime.combine(day, time.min, tzinfo=tz).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    event_time = func.coalesce(SourceItem.event_time_utc, SourceItem.captured_at)
    items = list((await session.execute(
        select(SourceItem).where(readable(SourceItem, user_id), event_time >= start, event_time < end)
        .order_by(event_time, SourceItem.id).limit(MAX_SOURCES + 1)
    )).scalars().all())
    truncated = len(items) > MAX_SOURCES
    items = items[:MAX_SOURCES]

    contexts_by_item: dict[UUID, list[ProcessedContext]] = {}
    if items:
        contexts = (await session.execute(
            select(ProcessedContext).where(
                readable(ProcessedContext, user_id), ProcessedContext.is_episode.is_(False),
                ProcessedContext.source_item_ids.overlap([item.id for item in items]),
            )
        )).scalars().all()
        for context in contexts:
            for source_id in context.source_item_ids:
                contexts_by_item.setdefault(source_id, []).append(context)

    sources = []
    for item in items:
        when = item.event_time_utc or item.captured_at
        sources.append({
            "source_item_id": str(item.id),
            "owner": "self" if item.user_id == user_id else "household_member",
            "item_type": item.item_type,
            "event_time": when.astimezone(tz).isoformat() if when else None,
            "event_time_source": item.event_time_source,
            "processing_status": item.processing_status,
            "processing_note": item.processing_error if item.processing_status in {"failed", "paused"} else None,
            "descriptions": [{
                "context_id": str(c.id), "context_type": c.context_type, "title": c.title,
                "summary": c.summary, "origin": _origin(c),
            } for c in contexts_by_item.get(item.id, [])],
        })

    memories = (await session.execute(
        select(TextMemory).where(
            readable(TextMemory, user_id), TextMemory.deleted_at.is_(None),
            TextMemory.occurred_at >= start, TextMemory.occurred_at < end,
        ).order_by(TextMemory.occurred_at, TextMemory.id).limit(MAX_TEXT)
    )).scalars().all()
    text_entries = [{
        "memory_id": str(m.id), "content": m.content,
        "content_form": (m.provenance or {}).get("content_form"),
        "source_app": (m.provenance or {}).get("source_app"),
        "occurred_at": m.occurred_at.astimezone(tz).isoformat() if m.occurred_at else None,
        "owner": "self" if m.user_id == user_id else "household_member",
    } for m in memories]

    statuses = Counter(item.processing_status for item in items)
    times = sorted((item.event_time_utc or item.captured_at) for item in items if item.event_time_utc or item.captured_at)
    cursor = (await session.execute(
        select(func.coalesce(func.max(MemoryChange.change_id), 0)).where(MemoryChange.user_id == user_id)
    )).scalar_one()
    return {
        "purpose": "evidence_bundle",
        "day": day.isoformat(),
        "timezone": timezone_name,
        "as_of": datetime.now(UTC).isoformat(),
        "range": {"start_inclusive": start.isoformat(), "end_exclusive": end.isoformat()},
        "change_cursor": int(cursor),
        "sources": sources,
        "text": text_entries,
        "coverage": {
            "complete": False,
            "by_status": dict(statuses),
            "unprocessed": sum(n for status, n in statuses.items() if status != "completed"),
            "first_event": times[0].astimezone(tz).isoformat() if times else None,
            "last_event": times[-1].astimezone(tz).isoformat() if times else None,
            "truncated": truncated,
            "notes": (
                "Only uploaded records with known event times and text saved for this day are included. "
                "Unprocessed items have no descriptions yet. Machine descriptions are not independent evidence."
            ),
        },
    }
