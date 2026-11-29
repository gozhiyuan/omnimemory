"""RET-02 and Family search: shared candidates, DB recheck, and CJK matching."""

import os
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app import rag
from app.db.household_models import Household, HouseholdMember, ResourceGrant
from app.db.models import Base, ProcessedContext, SourceItem, User
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")
NOON = datetime(2026, 11, 1, 20, tzinfo=UTC)


@pytest.fixture
async def database():
    schema = f"test_retrieval_{uuid4().hex}"
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(
        DATABASE_URL, poolclass=NullPool, connect_args={"server_settings": {"search_path": schema}}
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


def _settings():
    from app.config import get_settings

    return get_settings().model_copy(update={"rag_hybrid_enabled": True, "rag_fts_limit": 20, "rag_rrf_k": 60})


async def _retrieve(session, query, user_id):
    parsed = rag.ParsedQuery(original=query, date_range=None, entities={})
    return await rag.retrieve_context_hits(query, user_id=user_id, session=session, settings=_settings(),
                                           intent_override="memory_query", parsed_override=parsed,
                                           allow_rerank=False)


async def _household(database):
    alice, bob = uuid4(), uuid4()
    async with database() as session:
        session.add_all([User(id=alice), User(id=bob)])
        await session.flush()
        house = Household(name="Home")
        session.add(house)
        await session.flush()
        session.add_all([HouseholdMember(household_id=house.id, user_id=alice, role="admin"),
                         HouseholdMember(household_id=house.id, user_id=bob, role="member")])
        await session.commit()
    return alice, bob, house.id


async def _context(database, owner, summary, *, item_id=None):
    item_id, context_id = item_id or uuid4(), uuid4()
    async with database() as session:
        session.add(SourceItem(id=item_id, user_id=owner, storage_key=f"k/{item_id}", item_type="photo"))
        await session.flush()
        session.add(ProcessedContext(id=context_id, user_id=owner, context_type="activity_context", title="Day",
                                     summary=summary, source_item_ids=[item_id], is_episode=False,
                                     vector_text=summary, processor_versions={}, event_time_utc=NOON))
        await session.commit()
    return item_id, context_id


def _vector_hit(context_id, owner):
    return {"context_id": str(context_id), "score": 0.9,
            "payload": {"context_id": str(context_id), "user_id": str(owner), "context_type": "activity_context",
                        "event_time_utc": NOON.isoformat(), "title": "Day", "summary": "stale vector copy"}}


async def test_shared_contexts_are_offered_to_vector_search_and_revocation_applies_at_once(database, monkeypatch):
    alice, bob, house = await _household(database)
    item, context = await _context(database, bob, "Bob at the lake")
    async with database() as session:
        grant = ResourceGrant(owner_id=bob, household_id=house, resource_type="source_item", resource_id=item)
        session.add(grant)
        await session.commit()
    captured = {}

    def fake_search(query, limit=5, user_id=None, *, shared_context_ids=(), **kwargs):
        captured["shared"] = set(shared_context_ids)
        return [_vector_hit(context, bob)]

    monkeypatch.setattr(rag, "search_contexts", fake_search)
    async with database() as session:
        _, _, hits = await _retrieve(session, "lake", alice)
    assert captured["shared"] == {str(context)}
    assert [h["context_id"] for h in hits] == [str(context)]

    async with database() as session:
        stored = await session.get(ResourceGrant, grant.id)
        stored.revoked_at = NOON
        await session.commit()
        _, _, hits = await _retrieve(session, "lake", alice)
    assert captured["shared"] == set()
    assert hits == []  # the stale vector hit is dropped by the database recheck


async def test_stale_vectors_for_deleted_contexts_are_never_returned(database, monkeypatch):
    alice, _, _ = await _household(database)
    ghost = uuid4()  # a point whose context row no longer exists
    monkeypatch.setattr(rag, "search_contexts", lambda *a, **k: [_vector_hit(ghost, alice)])
    async with database() as session:
        _, _, hits = await _retrieve(session, "anything", alice)
    assert hits == []


async def test_chinese_names_and_phrases_are_found_without_word_boundaries(database, monkeypatch):
    alice, _, _ = await _household(database)
    _, context = await _context(database, alice, "今天和小王在海边吃饭")
    monkeypatch.setattr(rag, "search_contexts", lambda *a, **k: [])
    async with database() as session:
        _, _, hits = await _retrieve(session, "小王", alice)
    assert [h["context_id"] for h in hits] == [str(context)]
