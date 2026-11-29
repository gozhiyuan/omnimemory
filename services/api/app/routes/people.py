"""Owner-only person labels and aliases."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_user_id
from ..db.people_models import PersonLabel
from ..db.session import get_session
from ..people import normalized

router = APIRouter()


class PersonIn(BaseModel):
    label: str = Field(min_length=1, max_length=200)
    aliases: list[str] = Field(default_factory=list, max_length=30)
    note: str | None = Field(default=None, max_length=2000)
    external_ref: str | None = Field(default=None, max_length=1024)

    @field_validator("aliases")
    @classmethod
    def _clean(cls, values: list[str]) -> list[str]:
        cleaned = []
        for value in values:
            value = " ".join(value.split())
            if not value or len(value) > 100:
                raise ValueError("Aliases must be 1-100 characters")
            if normalized(value) not in {normalized(v) for v in cleaned}:
                cleaned.append(value)
        return cleaned


class PersonPatch(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=200)
    aliases: list[str] | None = Field(default=None, max_length=30)
    note: str | None = Field(default=None, max_length=2000)
    external_ref: str | None = Field(default=None, max_length=1024)

    _clean = field_validator("aliases")(lambda cls, v: PersonIn._clean(v) if v is not None else v)


class PersonOut(BaseModel):
    person_id: UUID
    label: str
    aliases: list[str]
    note: str | None
    external_ref: str | None


class PeopleOut(BaseModel):
    people: list[PersonOut]


def _out(p: PersonLabel) -> PersonOut:
    return PersonOut(person_id=p.id, label=p.label, aliases=list(p.aliases or []), note=p.note, external_ref=p.external_ref)


async def _check_unique(session: AsyncSession, user_id: UUID, names: list[str], exclude: UUID | None = None) -> None:
    rows = (await session.execute(select(PersonLabel).where(PersonLabel.user_id == user_id))).scalars().all()
    taken = {normalized(n) for p in rows if p.id != exclude for n in [p.label, *(p.aliases or [])]}
    clash = [n for n in names if normalized(n) in taken]
    if clash:
        raise HTTPException(status_code=409, detail=f"Already used for another person: {', '.join(clash)}")


async def _owned(session: AsyncSession, user_id: UUID, person_id: UUID) -> PersonLabel:
    person = await session.get(PersonLabel, person_id)
    if person is None or person.user_id != user_id:
        raise HTTPException(status_code=404, detail="Person not found")
    return person


@router.get("/memory/people", response_model=PeopleOut)
async def list_people(user_id: UUID = Depends(get_current_user_id), session: AsyncSession = Depends(get_session)) -> PeopleOut:
    rows = await session.execute(select(PersonLabel).where(PersonLabel.user_id == user_id).order_by(PersonLabel.label))
    return PeopleOut(people=[_out(p) for p in rows.scalars().all()])


@router.post("/memory/people", response_model=PersonOut)
async def create_person(payload: PersonIn, user_id: UUID = Depends(get_current_user_id),
                        session: AsyncSession = Depends(get_session)) -> PersonOut:
    await _check_unique(session, user_id, [payload.label, *payload.aliases])
    person = PersonLabel(user_id=user_id, label=payload.label.strip(), aliases=payload.aliases,
                         note=payload.note, external_ref=payload.external_ref)
    session.add(person)
    await session.commit()
    await session.refresh(person)
    return _out(person)


@router.patch("/memory/people/{person_id}", response_model=PersonOut)
async def update_person(person_id: UUID, payload: PersonPatch, user_id: UUID = Depends(get_current_user_id),
                        session: AsyncSession = Depends(get_session)) -> PersonOut:
    person = await _owned(session, user_id, person_id)
    label = payload.label.strip() if payload.label is not None else person.label
    aliases = payload.aliases if payload.aliases is not None else list(person.aliases or [])
    await _check_unique(session, user_id, [label, *aliases], exclude=person.id)
    person.label, person.aliases = label, aliases
    if payload.note is not None:
        person.note = payload.note
    if payload.external_ref is not None:
        person.external_ref = payload.external_ref
    person.updated_at = datetime.now(UTC)
    await session.commit()
    return _out(person)


@router.delete("/memory/people/{person_id}", response_model=PeopleOut)
async def delete_person(person_id: UUID, user_id: UUID = Depends(get_current_user_id),
                        session: AsyncSession = Depends(get_session)) -> PeopleOut:
    await session.delete(await _owned(session, user_id, person_id))
    await session.commit()
    return await list_people(user_id=user_id, session=session)
