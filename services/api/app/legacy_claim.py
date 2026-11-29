"""Operator-controlled claim of legacy data (MIG-01).

Data created while authentication was disabled belongs to the seeded
development user. An operator moves it to one real, identity-bound person
after a dry run. Every table with a ``user_id`` column is discovered from the
live schema, so tables added later are covered without editing a list.

- Claimed data stays private: no household grants are created.
- Legacy API keys stay with the development user and are revoked, so a
  development credential never gains access to the person's data.
- Login bindings, household memberships, and audit history are not moved.
- Settings merge with the person's own values taking precedence.
- Object keys are unchanged: access is decided by database ownership.
- Vector payload ownership is updated after the database commit.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Callable
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from .db.models import User, UserIdentity, UserSettings

# Not data the person owns, or must not change hands.
EXCLUDED_TABLES = {"users", "user_identities", "api_keys", "household_members", "audit_events", "user_settings"}


class ClaimError(RuntimeError):
    pass


def _deep_merge(base: dict, preferred: dict) -> dict:
    merged = dict(base)
    for key, value in preferred.items():
        merged[key] = _deep_merge(merged[key], value) if isinstance(value, dict) and isinstance(merged.get(key), dict) else value
    return merged


async def _owned_tables(session) -> list[str]:
    rows = await session.execute(text(
        "SELECT table_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND column_name = 'user_id' ORDER BY table_name"
    ))
    return [name for (name,) in rows if name not in EXCLUDED_TABLES]


def reassign_vector_owner(old: UUID, new: UUID) -> None:
    from qdrant_client.http import models as qmodels

    from .config import get_settings
    from .vectorstore import get_qdrant_client

    from .embedding_profiles import profile_collections

    settings = get_settings()
    client = get_qdrant_client()
    # Every embedding profile's collection, so a later rollback stays consistent.
    for collection in profile_collections(client, settings.qdrant_collection):
        client.set_payload(
            collection_name=collection,
            payload={"user_id": str(new)},
            points=qmodels.Filter(must=[qmodels.FieldCondition(key="user_id", match=qmodels.MatchValue(value=str(old)))]),
        )


async def claim(factory, from_user: UUID, to_user: UUID, *, apply: bool,
                reassign_vectors: Callable[[UUID, UUID], None] = reassign_vector_owner) -> dict[str, Any]:
    if from_user == to_user:
        raise ClaimError("Source and target must differ")
    async with factory() as session:
        if await session.get(User, from_user) is None:
            raise ClaimError("Legacy user does not exist")
        if await session.get(User, to_user) is None:
            raise ClaimError("Target user does not exist")
        bound = await session.execute(select(UserIdentity.id).where(UserIdentity.user_id == to_user).limit(1))
        if bound.scalar_one_or_none() is None:
            raise ClaimError("Target has no reviewed login binding; bind it with app.scripts.bind_oidc_identity first")

        tables = await _owned_tables(session)
        counts = {}
        for table in tables:
            counts[table] = (await session.execute(
                text(f'SELECT count(*) FROM "{table}" WHERE user_id = :u'), {"u": from_user}
            )).scalar_one()
        report: dict[str, Any] = {"from": str(from_user), "to": str(to_user), "applied": False,
                                  "tables": {t: n for t, n in counts.items() if n}}
        if not apply:
            return report

        # Serialize against concurrent writers for both owners.
        await session.execute(select(User.id).where(User.id.in_([from_user, to_user])).with_for_update())
        for table, count in counts.items():
            if count:
                try:
                    async with session.begin_nested():
                        await session.execute(text(f'UPDATE "{table}" SET user_id = :to WHERE user_id = :from'),
                                              {"to": to_user, "from": from_user})
                except IntegrityError as exc:
                    await session.rollback()
                    raise ClaimError(
                        f"{table}: the target already has conflicting records; nothing was changed"
                    ) from exc
        legacy_settings = (await session.execute(
            select(UserSettings).where(UserSettings.user_id == from_user))).scalar_one_or_none()
        if legacy_settings is not None:
            mine = (await session.execute(
                select(UserSettings).where(UserSettings.user_id == to_user))).scalar_one_or_none()
            if mine is None:
                legacy_settings.user_id = to_user
            else:
                mine.settings = _deep_merge(legacy_settings.settings or {}, mine.settings or {})
                await session.delete(legacy_settings)
        revoked = await session.execute(
            text("UPDATE api_keys SET revoked_at = :now WHERE user_id = :u AND revoked_at IS NULL"),
            {"now": datetime.now(UTC), "u": from_user},
        )
        await session.commit()
    reassign_vectors(from_user, to_user)
    report.update(applied=True, revoked_legacy_api_keys=revoked.rowcount or 0)
    return report
