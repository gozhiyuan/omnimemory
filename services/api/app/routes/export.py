"""Generic export of the owner's own library (EXP-01).

Produces a zip that any tool can read, with no note-platform dependency:

- ``export.json``: source items, contexts, text memories, and legacy
  summaries and chats, each with provenance and stable IDs.
- ``days/YYYY-MM-DD.md``: a readable evidence log per local day, citing IDs.
- ``attachments.json``: media object keys to fetch separately (media bytes are
  not embedded; use ``/storage/download-url`` or a backup).
- ``README.md``: what the files mean.

Only records the owner owns are exported. Records shared by other household
members, and forgotten (deleted) records, are excluded.
"""

from __future__ import annotations

import io
import json
import zipfile
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import owned
from ..auth import get_current_user_id
from ..db.models import ChatMessage, ChatSession, DailySummary, ProcessedContext, SourceItem
from ..db.session import get_session
from ..db.text_memory_models import TextMemory

router = APIRouter()
FORMAT = "omnimemory-export/1"


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _label(provenance: dict) -> str:
    form = (provenance.get("content_form") or "user_quote").replace("_", " ")
    app = provenance.get("source_app")
    return f"({form}, {app})" if app else f"({form})"


async def _collect(session: AsyncSession, user_id: UUID) -> dict[str, Any]:
    items = (await session.execute(
        select(SourceItem).where(owned(SourceItem, user_id)).order_by(SourceItem.event_time_utc, SourceItem.id)
    )).scalars().all()
    contexts = (await session.execute(
        select(ProcessedContext).where(owned(ProcessedContext, user_id))
        .order_by(ProcessedContext.event_time_utc, ProcessedContext.id)
    )).scalars().all()
    memories = (await session.execute(
        select(TextMemory).where(owned(TextMemory, user_id), TextMemory.deleted_at.is_(None))
        .order_by(TextMemory.captured_at, TextMemory.id)
    )).scalars().all()
    summaries = (await session.execute(
        select(DailySummary).where(DailySummary.user_id == user_id).order_by(DailySummary.summary_date)
    )).scalars().all()
    chats = (await session.execute(
        select(ChatSession).where(ChatSession.user_id == user_id).order_by(ChatSession.created_at)
    )).scalars().all()
    messages = (await session.execute(
        select(ChatMessage).where(ChatMessage.user_id == user_id).order_by(ChatMessage.created_at)
    )).scalars().all()
    by_chat: dict[UUID, list[dict]] = defaultdict(list)
    for message in messages:
        by_chat[message.session_id].append({
            "role": message.role, "content": message.content, "sources": message.sources,
            "created_at": _iso(message.created_at),
        })
    return {
        "source_items": [{
            "id": str(i.id), "item_type": i.item_type, "provider": i.provider, "external_id": i.external_id,
            "storage_key": i.storage_key, "content_type": i.content_type, "original_filename": i.original_filename,
            "captured_at": _iso(i.captured_at), "event_time_utc": _iso(i.event_time_utc),
            "event_time_source": i.event_time_source, "processing_status": i.processing_status,
        } for i in items],
        "contexts": [{
            "id": str(c.id), "context_type": c.context_type, "title": c.title, "summary": c.summary,
            "keywords": c.keywords, "event_time_utc": _iso(c.event_time_utc), "is_episode": c.is_episode,
            "source_item_ids": [str(v) for v in c.source_item_ids],
            "edited_by_user": bool((c.processor_versions or {}).get("edited_by_user")),
            "generated": not (c.processor_versions or {}).get("edited_by_user"),
        } for c in contexts],
        "text_memories": [{
            "id": str(m.id), "original_content": m.original_content, "content": m.content,
            "provenance": m.provenance, "occurred_at": _iso(m.occurred_at), "captured_at": _iso(m.captured_at),
            "revision": m.revision,
        } for m in memories],
        "legacy": {
            "daily_summaries": [{
                "date": s.summary_date.isoformat(), "summary": s.summary, "metadata": s.summary_metadata,
            } for s in summaries],
            "chats": [{
                "id": str(c.id), "title": c.title, "created_at": _iso(c.created_at), "messages": by_chat.get(c.id, []),
            } for c in chats],
        },
    }


def _days(data: dict[str, Any], tz: ZoneInfo) -> dict[str, list[str]]:
    days: dict[str, list[str]] = defaultdict(list)

    def local_day(stamp: str | None) -> str | None:
        return datetime.fromisoformat(stamp).astimezone(tz).date().isoformat() if stamp else None

    for context in data["contexts"]:
        day = local_day(context["event_time_utc"])
        if day:
            origin = "corrected by you" if context["edited_by_user"] else "machine description"
            sources = ", ".join(context["source_item_ids"])
            days[day].append(f"- **{context['title']}** ({origin}): {context['summary']}  \n  sources: {sources}")
    for memory in data["text_memories"]:
        day = local_day(memory["occurred_at"]) or local_day(memory["captured_at"])
        if day:
            days[day].append(f"- {memory['content']} {_label(memory['provenance'])}  \n  memory: {memory['id']}")
    for summary in data["legacy"]["daily_summaries"]:
        if summary["summary"]:
            days[summary["date"]].append(f"- Daily summary (legacy, generated): {summary['summary']}")
    return days


README = """# OmniMemory export

- `export.json`: everything below with stable IDs and provenance.
- `days/`: one Markdown evidence log per local day. Machine descriptions,
  your corrections, and saved text are labeled; IDs cite the sources.
- `attachments.json`: media object keys. Media bytes are not included.

Only records you own are included. Generated text is labeled as generated
and is not independent evidence of what happened.
"""


@router.get("/memory/export")
async def export_library(
    timezone_name: str = Query(default="UTC", alias="timezone", max_length=64),
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> Response:
    try:
        tz = ZoneInfo(timezone_name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Use a valid IANA time zone") from exc
    data = await _collect(session, user_id)
    exported_at = datetime.now(UTC)
    document = {"format": FORMAT, "exported_at": exported_at.isoformat(), "owner_id": str(user_id),
                "timezone": timezone_name, **data}
    attachments = [{
        "source_item_id": item["id"], "storage_key": item["storage_key"],
        "content_type": item["content_type"], "item_type": item["item_type"],
    } for item in data["source_items"] if item["storage_key"]]

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("README.md", README)
        archive.writestr("export.json", json.dumps(document, indent=2, ensure_ascii=False))
        archive.writestr("attachments.json", json.dumps(attachments, indent=2, ensure_ascii=False))
        for day, lines in sorted(_days(data, tz).items()):
            archive.writestr(f"days/{day}.md", f"# {day}\n\n" + "\n".join(lines) + "\n")
    filename = f"omnimemory-export-{exported_at:%Y%m%d}.zip"
    return Response(content=buffer.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'})
