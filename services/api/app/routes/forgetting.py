"""List and lift the owner's forgotten-import tombstones."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_user_id
from ..db.forgetting_models import ImportTombstone
from ..db.session import get_session
from ..forgetting import allow_reimport

router = APIRouter()


class ForgottenImport(BaseModel):
    provider: str
    external_id: str
    deleted_at: datetime


class ForgottenImports(BaseModel):
    imports: list[ForgottenImport]


@router.get("/memory/forgotten-imports", response_model=ForgottenImports)
async def list_forgotten_imports(
    limit: int = Query(default=200, ge=1, le=1000),
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> ForgottenImports:
    rows = await session.execute(
        select(ImportTombstone).where(ImportTombstone.user_id == user_id)
        .order_by(ImportTombstone.deleted_at.desc()).limit(limit)
    )
    return ForgottenImports(imports=[
        ForgottenImport(provider=r.provider, external_id=r.external_id, deleted_at=r.deleted_at)
        for r in rows.scalars().all()
    ])


@router.delete("/memory/forgotten-imports", response_model=ForgottenImports)
async def lift_forgotten_import(
    provider: str = Query(min_length=1, max_length=64),
    external_id: str = Query(min_length=1, max_length=1024),
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> ForgottenImports:
    """Allow one explicit re-import of a record the owner previously forgot."""
    if not await allow_reimport(session, user_id, provider, external_id):
        raise HTTPException(status_code=404, detail="No forgotten import with that identifier")
    return await list_forgotten_imports(user_id=user_id, session=session, limit=200)
