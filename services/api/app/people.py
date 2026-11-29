"""Interpret people's names and aliases in the asking owner's context (MEM-02).

Labels are retrieval aids, not identities: a vision model never assigns
them, equal names never merge, and another person's "Mom" never resolves.
``expand_query`` returns the other names to search for when a query mentions
one of the owner's labels or aliases.
"""

from __future__ import annotations

import re
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .db.people_models import PersonLabel

_CJK = re.compile(r"[぀-ヿ㐀-䶿一-鿿가-힯]")


def _mentions(query: str, name: str) -> bool:
    if not name:
        return False
    if _CJK.search(name):
        return name in query  # CJK has no word boundaries
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", query, flags=re.IGNORECASE) is not None


def normalized(name: str) -> str:
    return " ".join(name.split()).casefold()


async def expand_query(session: AsyncSession, user_id: UUID, query: str) -> list[str]:
    rows = (await session.execute(select(PersonLabel).where(PersonLabel.user_id == user_id))).scalars().all()
    expansions: list[str] = []
    for person in rows:
        names = [person.label, *(person.aliases or [])]
        matched = [name for name in names if _mentions(query, name)]
        if matched:
            for name in names:
                if name not in matched and name not in expansions:
                    expansions.append(name)
    return expansions
