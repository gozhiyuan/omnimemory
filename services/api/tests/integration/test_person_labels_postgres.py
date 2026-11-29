"""MEM-02: person labels and aliases interpreted in each owner's context."""

import os
from uuid import uuid4

import httpx
import pytest
from app import people
from app.auth import AuthUser, get_current_user
from app.db.models import Base, User
from app.db.session import get_session
from app.main import app
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")


@pytest.fixture
async def database():
    schema = f"test_people_{uuid4().hex}"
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


@pytest.fixture
async def api(database):
    current = {}

    async def session():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        def act(user_id, **extra):
            current["user"] = AuthUser(id=user_id, subject=str(user_id), **extra)
            return client
        yield act
    app.dependency_overrides.clear()


async def _users(database, n=2):
    ids = [uuid4() for _ in range(n)]
    async with database() as session:
        session.add_all([User(id=i) for i in ids])
        await session.commit()
    return ids


async def test_same_alias_means_different_people_for_different_owners(api, database):
    alice, bob = await _users(database)
    a = await api(alice).post("/memory/people", json={"label": "Linda Chen", "aliases": ["Mom", "妈妈"]})
    b = await api(bob).post("/memory/people", json={"label": "Grace Park", "aliases": ["Mom"]})
    assert a.status_code == b.status_code == 200, a.text
    async with database() as session:
        assert await people.expand_query(session, alice, "What did Mom cook?") == ["Linda Chen", "妈妈"]
        assert await people.expand_query(session, bob, "What did mom cook?") == ["Grace Park"]
        assert await people.expand_query(session, alice, "Lunch with Momo") == []  # whole words only
        assert await people.expand_query(session, alice, "和妈妈吃饭") == ["Linda Chen", "Mom"]
    assert [p["label"] for p in (await api(bob).get("/memory/people")).json()["people"]] == ["Grace Park"]


async def test_labels_are_owner_only_and_aliases_unique_per_owner(api, database):
    alice, bob = await _users(database)
    created = (await api(alice).post("/memory/people", json={"label": "Linda Chen", "aliases": ["Mom"]})).json()
    duplicate = await api(alice).post("/memory/people", json={"label": "Someone Else", "aliases": ["mom"]})
    assert duplicate.status_code == 409
    assert (await api(bob).patch(f"/memory/people/{created['person_id']}", json={"aliases": ["x"]})).status_code == 404
    assert (await api(bob).delete(f"/memory/people/{created['person_id']}")).status_code == 404
    updated = await api(alice).patch(f"/memory/people/{created['person_id']}", json={"aliases": ["Mom", "Ma"]})
    assert updated.json()["aliases"] == ["Mom", "Ma"]
    key = api(alice, credential_type="api_key", claims={"api_key_id": "k", "scopes": ["memory:read"]})
    assert (await key.post("/memory/people", json={"label": "X"})).status_code == 403
    assert (await api(alice).delete(f"/memory/people/{created['person_id']}")).status_code == 200


async def test_retrieval_finds_records_by_another_name_for_the_same_person(api, database, monkeypatch):
    from datetime import UTC, datetime

    from app import rag
    from app.config import get_settings
    from app.db.models import ProcessedContext, SourceItem

    alice, bob = await _users(database)
    await api(alice).post("/memory/people", json={"label": "Linda", "aliases": ["Mom"]})
    item, context = uuid4(), uuid4()
    async with database() as session:
        session.add(SourceItem(id=item, user_id=alice, storage_key="k", item_type="photo"))
        await session.flush()
        session.add(ProcessedContext(id=context, user_id=alice, context_type="activity_context", title="Dinner",
                                     summary="Linda made dumplings", source_item_ids=[item], is_episode=False,
                                     vector_text="x", processor_versions={},
                                     event_time_utc=datetime(2026, 11, 1, tzinfo=UTC)))
        await session.commit()
    monkeypatch.setattr(rag, "search_contexts", lambda *a, **k: [])
    settings = get_settings().model_copy(update={"rag_hybrid_enabled": True})

    async def ask(user, question):
        async with database() as session:
            _, _, hits = await rag.retrieve_context_hits(
                question, user_id=user, session=session, settings=settings, intent_override="memory_query",
                parsed_override=rag.ParsedQuery(original=question, date_range=None, entities={}), allow_rerank=False)
            return [h["context_id"] for h in hits]

    assert await ask(alice, "What did Mom cook?") == [str(context)]
    assert await ask(bob, "What did Mom cook?") == []
