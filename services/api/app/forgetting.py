"""Non-resurrection of forgotten imports (LIFE-01).

Deleting an item that came from a provider (Google Photos, a paired device)
records its provider identifier. Import paths check it and skip the record.
Only the owner, in an interactive session, can lift a tombstone to allow an
explicit re-import.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .db.forgetting_models import ImportTombstone


async def remember_forgotten(session: AsyncSession, user_id: UUID, provider: str | None, external_id: str | None) -> None:
    if not provider or not external_id:
        return
    await session.execute(
        insert(ImportTombstone).values(user_id=user_id, provider=provider, external_id=external_id)
        .on_conflict_do_nothing(index_elements=["user_id", "provider", "external_id"])
    )


async def is_forgotten(session: AsyncSession, user_id: UUID, provider: str, external_id: str) -> bool:
    row = await session.execute(select(ImportTombstone.external_id).where(
        ImportTombstone.user_id == user_id, ImportTombstone.provider == provider,
        ImportTombstone.external_id == external_id,
    ))
    return row.scalar_one_or_none() is not None


async def allow_reimport(session: AsyncSession, user_id: UUID, provider: str, external_id: str) -> bool:
    result = await session.execute(delete(ImportTombstone).where(
        ImportTombstone.user_id == user_id, ImportTombstone.provider == provider,
        ImportTombstone.external_id == external_id,
    ))
    await session.commit()
    return bool(result.rowcount)
