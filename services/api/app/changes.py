"""Record memory changes in one ordered, owner-scoped log.

PostgreSQL sequences do not establish commit order. A writer must hold the
owner's row lock (``lock_owner``) from the moment a change row receives its ID
until commit, so a reader's cursor can never skip an earlier change that was
still uncommitted. ``record_change`` takes the lock itself; call it as the
last statement before commit to keep the lock window short.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.change_models import CHANGE_KINDS, RESOURCE_TYPES, MemoryChange
from .db.models import User


async def lock_owner(session: AsyncSession, user_id: UUID) -> None:
    await session.execute(
        insert(User).values(id=user_id).on_conflict_do_nothing(index_elements=[User.id])
    )
    await session.execute(select(User.id).where(User.id == user_id).with_for_update())


async def record_change(
    session: AsyncSession,
    user_id: UUID,
    resource_type: str,
    resource_id: UUID,
    kind: str,
    *,
    revision: int | None = None,
) -> MemoryChange:
    if resource_type not in RESOURCE_TYPES:
        raise ValueError(f"Unknown resource type {resource_type!r}")
    if kind not in CHANGE_KINDS:
        raise ValueError(f"Unknown change kind {kind!r}")
    await lock_owner(session, user_id)
    change = MemoryChange(
        user_id=user_id, resource_type=resource_type, resource_id=resource_id,
        revision=revision, kind=kind,
    )
    session.add(change)
    return change
