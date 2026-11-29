"""Transactional selective text capture, correction, and deletion operations."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .access import readable, writable
from .changes import lock_owner, record_change
from .db.text_memory_models import TextMemory, TextMemoryRevision


def request_fingerprint(payload: dict) -> str:
    """Fingerprint the normalized operation, including provenance and event time."""
    encoded = json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


async def _lock_owner(session: AsyncSession, user_id: UUID) -> None:
    """Serialize each owner's writes; see ``app.changes`` for why."""
    await lock_owner(session, user_id)


async def get_owned_memory(
    session: AsyncSession, user_id: UUID, memory_id: UUID, *, for_change: bool = False
) -> TextMemory:
    """Load a live memory the user may read, or (``for_change``) may modify."""
    visible = writable(TextMemory, user_id) if for_change else readable(TextMemory, user_id)
    result = await session.execute(
        select(TextMemory).where(TextMemory.id == memory_id, visible)
    )
    memory = result.scalar_one_or_none()
    if memory is None or memory.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Memory not found")
    return memory


def _snapshot(memory: TextMemory, *, reason: str | None = None) -> dict:
    return {
        "content": memory.content,
        "provenance": memory.provenance,
        "occurred_at": memory.occurred_at.isoformat() if memory.occurred_at else None,
        "reason": reason,
    }


async def capture_text(
    session: AsyncSession, user_id: UUID, payload: dict
) -> tuple[TextMemory, bool]:
    """Atomically save a private memory or return the same completed operation."""
    key = payload["idempotency_key"]
    fingerprint = request_fingerprint(payload)
    try:
        await _lock_owner(session, user_id)
        result = await session.execute(
            select(TextMemory).where(
                writable(TextMemory, user_id), TextMemory.idempotency_key == key
            )
        )
        existing = result.scalar_one_or_none()
        if existing is not None:
            if existing.deleted_at is not None:
                raise HTTPException(
                    status_code=410,
                    detail="This operation was deleted; use a new operation ID only for an explicit new import",
                )
            if existing.request_fingerprint != fingerprint:
                raise HTTPException(
                    status_code=409,
                    detail="Idempotency key was already used for different content",
                )
            await session.commit()
            return existing, False

        derived_from = [UUID(value) for value in payload["derived_from"]]
        if derived_from:
            result = await session.execute(
                select(TextMemory.id).where(
                    TextMemory.id.in_(derived_from),
                    writable(TextMemory, user_id),
                    TextMemory.deleted_at.is_(None),
                )
            )
            if len(result.scalars().all()) != len(set(derived_from)):
                raise HTTPException(
                    status_code=404, detail="A source memory was not found"
                )

        now = datetime.now(UTC)
        occurred_at = (
            datetime.fromisoformat(payload["occurred_at"])
            if payload["occurred_at"]
            else None
        )
        provenance = {
            key: value
            for key, value in payload.items()
            if key not in {"idempotency_key", "content", "occurred_at", "visibility"}
        }
        provenance["content_sha256"] = hashlib.sha256(
            payload["content"].encode("utf-8")
        ).hexdigest()
        provenance["submitted_by"] = str(user_id)
        provenance["confirmation_status"] = "user_selected"
        memory = TextMemory(
            id=uuid4(),
            user_id=user_id,
            idempotency_key=key,
            request_fingerprint=fingerprint,
            original_content=payload["content"],
            content=payload["content"],
            provenance=provenance,
            occurred_at=occurred_at,
            captured_at=now,
            updated_at=now,
            visibility="private",
            revision=1,
        )
        session.add(memory)
        await session.flush()
        session.add(
            TextMemoryRevision(
                memory_id=memory.id,
                user_id=user_id,
                revision=1,
                kind="created",
                snapshot=_snapshot(memory),
            )
        )
        await record_change(session, user_id, "text_memory", memory.id, "created", revision=1)
        await session.commit()
        return memory, True
    except Exception:
        await session.rollback()
        raise


async def correct_text(
    session: AsyncSession,
    user_id: UUID,
    memory_id: UUID,
    *,
    expected_revision: int,
    content: str,
    reason: str | None,
) -> TextMemory:
    """Retain original testimony and append an explicit human correction."""
    try:
        await _lock_owner(session, user_id)
        memory = await get_owned_memory(session, user_id, memory_id, for_change=True)
        if memory.revision != expected_revision:
            raise HTTPException(
                status_code=409,
                detail="Memory changed; read its current revision before correcting",
            )
        memory.content = content
        memory.revision += 1
        memory.updated_at = datetime.now(UTC)
        session.add(
            TextMemoryRevision(
                memory_id=memory.id,
                user_id=user_id,
                revision=memory.revision,
                kind="corrected",
                snapshot=_snapshot(memory, reason=reason),
            )
        )
        await record_change(
            session, user_id, "text_memory", memory.id, "corrected", revision=memory.revision
        )
        await session.commit()
        return memory
    except Exception:
        await session.rollback()
        raise


async def delete_text(
    session: AsyncSession, user_id: UUID, memory_id: UUID, *, expected_revision: int
) -> TextMemory:
    """Erase stored text and revision bodies while preserving a minimal tombstone."""
    try:
        await _lock_owner(session, user_id)
        memory = await get_owned_memory(session, user_id, memory_id, for_change=True)
        if memory.revision != expected_revision:
            raise HTTPException(
                status_code=409,
                detail="Memory changed; read its current revision before deleting",
            )
        now = datetime.now(UTC)
        memory.original_content = ""
        memory.content = ""
        memory.provenance = {}
        memory.occurred_at = None
        memory.deleted_at = now
        memory.updated_at = now
        memory.revision += 1
        await session.execute(
            update(TextMemoryRevision)
            .where(
                TextMemoryRevision.memory_id == memory_id,
                TextMemoryRevision.user_id == user_id,
            )
            .values(snapshot={})
        )
        session.add(
            TextMemoryRevision(
                memory_id=memory.id,
                user_id=user_id,
                revision=memory.revision,
                kind="deleted",
                snapshot={},
            )
        )
        await record_change(
            session, user_id, "text_memory", memory.id, "deleted", revision=memory.revision
        )
        await session.commit()
        return memory
    except Exception:
        await session.rollback()
        raise
