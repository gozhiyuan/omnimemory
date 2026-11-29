"""Household membership and explicit, revocable Family sharing.

Sharing never changes ownership and never happens implicitly: only the owner,
in an interactive session, can grant or revoke. Administrators manage
membership but get no access to anyone's private records.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..access import writable
from ..auth import get_current_user_id
from ..db.household_models import Household, HouseholdInvitation, HouseholdMember, ResourceGrant
from ..db.models import ProcessedContext, SourceItem, User
from ..db.session import get_session
from ..db.text_memory_models import TextMemory

router = APIRouter()
INVITATION_TTL = timedelta(days=7)
RESOURCE_MODELS = {"source_item": SourceItem, "processed_context": ProcessedContext, "text_memory": TextMemory}


class HouseholdCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class JoinRequest(BaseModel):
    code: str = Field(min_length=8, max_length=128)


class MemberOut(BaseModel):
    user_id: UUID
    display_name: str | None
    role: Literal["admin", "member"]
    joined_at: datetime


class HouseholdOut(BaseModel):
    id: UUID
    name: str
    role: Literal["admin", "member"]


class HouseholdView(BaseModel):
    household: HouseholdOut | None
    members: list[MemberOut]


class InvitationOut(BaseModel):
    code: str
    expires_at: datetime


class GrantRequest(BaseModel):
    resource_type: Literal["source_item", "processed_context", "text_memory"]
    resource_id: UUID


class GrantOut(BaseModel):
    grant_id: UUID
    resource_type: str
    resource_id: UUID
    household_id: UUID
    created_at: datetime
    revoked_at: datetime | None = None


def _hash_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


async def _membership(session: AsyncSession, user_id: UUID) -> HouseholdMember | None:
    result = await session.execute(select(HouseholdMember).where(HouseholdMember.user_id == user_id))
    return result.scalar_one_or_none()


async def _view(session: AsyncSession, user_id: UUID) -> HouseholdView:
    member = await _membership(session, user_id)
    if member is None:
        return HouseholdView(household=None, members=[])
    household = await session.get(Household, member.household_id)
    rows = await session.execute(
        select(HouseholdMember, User.display_name)
        .join(User, User.id == HouseholdMember.user_id)
        .where(HouseholdMember.household_id == member.household_id)
        .order_by(HouseholdMember.joined_at)
    )
    return HouseholdView(
        household=HouseholdOut(id=household.id, name=household.name, role=member.role),
        members=[
            MemberOut(user_id=row.user_id, display_name=name, role=row.role, joined_at=row.joined_at)
            for row, name in rows.all()
        ],
    )


@router.get("/households/me", response_model=HouseholdView)
async def get_my_household(
    user_id: UUID = Depends(get_current_user_id), session: AsyncSession = Depends(get_session)
) -> HouseholdView:
    return await _view(session, user_id)


@router.post("/households", response_model=HouseholdView)
async def create_household(
    payload: HouseholdCreate,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> HouseholdView:
    if await _membership(session, user_id) is not None:
        raise HTTPException(status_code=409, detail="You already belong to a household")
    household = Household(name=payload.name.strip(), created_by=user_id)
    session.add(household)
    await session.flush()
    session.add(HouseholdMember(household_id=household.id, user_id=user_id, role="admin"))
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="You already belong to a household") from exc
    return await _view(session, user_id)


@router.post("/households/invitations", response_model=InvitationOut)
async def create_invitation(
    user_id: UUID = Depends(get_current_user_id), session: AsyncSession = Depends(get_session)
) -> InvitationOut:
    member = await _membership(session, user_id)
    if member is None or member.role != "admin":
        raise HTTPException(status_code=403, detail="Only a household administrator can invite")
    code = secrets.token_urlsafe(18)
    expires_at = datetime.now(UTC) + INVITATION_TTL
    session.add(HouseholdInvitation(
        household_id=member.household_id, code_hash=_hash_code(code), created_by=user_id, expires_at=expires_at,
    ))
    await session.commit()
    return InvitationOut(code=code, expires_at=expires_at)


@router.post("/households/join", response_model=HouseholdView)
async def join_household(
    payload: JoinRequest,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> HouseholdView:
    if await _membership(session, user_id) is not None:
        raise HTTPException(status_code=409, detail="You already belong to a household")
    result = await session.execute(
        select(HouseholdInvitation)
        .where(HouseholdInvitation.code_hash == _hash_code(payload.code))
        .with_for_update()
    )
    invitation = result.scalar_one_or_none()
    now = datetime.now(UTC)
    if invitation is None or invitation.used_at is not None or invitation.expires_at <= now:
        raise HTTPException(status_code=404, detail="Invitation not found or expired")
    invitation.used_by, invitation.used_at = user_id, now
    session.add(HouseholdMember(household_id=invitation.household_id, user_id=user_id, role="member"))
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="You already belong to a household") from exc
    return await _view(session, user_id)


@router.delete("/households/members/{member_id}", response_model=HouseholdView)
async def remove_member(
    member_id: UUID,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> HouseholdView:
    actor = await _membership(session, user_id)
    target = await _membership(session, member_id)
    if actor is None or target is None or target.household_id != actor.household_id:
        raise HTTPException(status_code=404, detail="Member not found")
    if member_id != user_id and actor.role != "admin":
        raise HTTPException(status_code=403, detail="Only an administrator can remove another member")
    if target.role == "admin":
        admins = await session.execute(select(HouseholdMember).where(
            HouseholdMember.household_id == actor.household_id, HouseholdMember.role == "admin",
        ))
        others = await session.execute(select(HouseholdMember).where(
            HouseholdMember.household_id == actor.household_id, HouseholdMember.user_id != member_id,
        ))
        if len(admins.scalars().all()) == 1 and others.scalars().first() is not None:
            raise HTTPException(status_code=409, detail="Promote another administrator before leaving")
    await session.delete(target)
    await session.commit()
    return await _view(session, user_id)


def _grant_out(grant: ResourceGrant) -> GrantOut:
    return GrantOut(
        grant_id=grant.id, resource_type=grant.resource_type, resource_id=grant.resource_id,
        household_id=grant.household_id, created_at=grant.created_at, revoked_at=grant.revoked_at,
    )


@router.post("/memory/grants", response_model=GrantOut)
async def share_with_household(
    payload: GrantRequest,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> GrantOut:
    model = RESOURCE_MODELS[payload.resource_type]
    owned = await session.execute(select(model.id).where(model.id == payload.resource_id, writable(model, user_id)))
    if owned.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Memory not found")
    member = await _membership(session, user_id)
    if member is None:
        raise HTTPException(status_code=409, detail="Join or create a household before sharing")
    existing = await session.execute(select(ResourceGrant).where(
        ResourceGrant.resource_type == payload.resource_type,
        ResourceGrant.resource_id == payload.resource_id,
        ResourceGrant.household_id == member.household_id,
        ResourceGrant.revoked_at.is_(None),
    ))
    grant = existing.scalar_one_or_none()
    if grant is None:
        grant = ResourceGrant(
            owner_id=user_id, household_id=member.household_id,
            resource_type=payload.resource_type, resource_id=payload.resource_id,
        )
        session.add(grant)
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            grant = (await session.execute(select(ResourceGrant).where(
                ResourceGrant.resource_type == payload.resource_type,
                ResourceGrant.resource_id == payload.resource_id,
                ResourceGrant.household_id == member.household_id,
                ResourceGrant.revoked_at.is_(None),
            ))).scalar_one()
        await session.refresh(grant)
    return _grant_out(grant)


@router.get("/memory/grants", response_model=list[GrantOut])
async def list_my_grants(
    resource_type: Literal["source_item", "processed_context", "text_memory"] | None = None,
    resource_id: UUID | None = None,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> list[GrantOut]:
    statement = select(ResourceGrant).where(ResourceGrant.owner_id == user_id, ResourceGrant.revoked_at.is_(None))
    if resource_type:
        statement = statement.where(ResourceGrant.resource_type == resource_type)
    if resource_id:
        statement = statement.where(ResourceGrant.resource_id == resource_id)
    rows = await session.execute(statement.order_by(ResourceGrant.created_at.desc()).limit(500))
    return [_grant_out(grant) for grant in rows.scalars().all()]


@router.delete("/memory/grants/{grant_id}", response_model=GrantOut)
async def revoke_grant(
    grant_id: UUID,
    user_id: UUID = Depends(get_current_user_id),
    session: AsyncSession = Depends(get_session),
) -> GrantOut:
    grant = await session.get(ResourceGrant, grant_id)
    if grant is None or grant.owner_id != user_id:
        raise HTTPException(status_code=404, detail="Grant not found")
    if grant.revoked_at is None:
        grant.revoked_at = datetime.now(UTC)
        await session.commit()
    return _grant_out(grant)
