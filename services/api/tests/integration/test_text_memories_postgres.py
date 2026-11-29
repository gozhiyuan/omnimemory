"""Real PostgreSQL checks; each test uses and drops an isolated schema.

Set OMNIMEMORY_TEST_DATABASE_URL to a disposable postgresql+asyncpg database URL.
No application or home database configuration is used as an implicit fallback.
"""

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from app.auth import AuthUser, get_current_user
from app.db.models import User
from app.db.session import get_session
from app.db.text_memory_models import TextMemory, TextMemoryRevision
from app.routes import text_memories as routes
from app.routes.text_memories import IngestTextMemoryRequest
from app.text_memories import capture_text
from fastapi import FastAPI
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured"
)


@pytest.fixture
async def database():
    schema = f"test_text_memory_{uuid4().hex}"
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(
        DATABASE_URL,
        poolclass=NullPool,
        connect_args={"server_settings": {"search_path": schema}},
    )
    try:
        async with engine.begin() as connection:
            await connection.run_sync(lambda sync: User.__table__.create(sync))
            migrations = Path(__file__).resolve().parents[2] / "migrations"
            for name in ("015_selective_text_memories.sql", "018_memory_changes.sql", "019_households_and_grants.sql"):
                for statement in (migrations / name).read_text().split(";"):
                    if statement.strip():
                        await connection.exec_driver_sql(statement)
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


@pytest.fixture
async def api(database, monkeypatch):
    application = FastAPI()
    application.include_router(routes.router, prefix="/memory")
    owner = AuthUser(id=uuid4(), subject="owner")
    identity = {"user": owner}
    application.dependency_overrides[get_current_user] = lambda: identity["user"]

    async def session():
        async with database() as current:
            yield current

    application.dependency_overrides[get_session] = session
    monkeypatch.setattr(
        routes,
        "get_settings",
        lambda: SimpleNamespace(
            text_capture_enabled=True, text_capture_max_chars=20_000
        ),
    )
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://test"
    ) as client:
        yield client, identity, owner


def capture_payload(key="operation-1", content="Today I met Alice. 今天和小王吃饭。"):
    return {
        "idempotency_key": key,
        "content": content,
        "source_kind": "chat_excerpt",
        "source_app": "ChatGPT",
        "conversation_ref": "test-session",
        "message_ref": "message-1",
    }


async def test_capture_replay_conflict_and_original_provenance(api, database):
    client, _, owner = api
    first = await client.post("/memory/ingest", json=capture_payload())
    assert first.status_code == 200, first.text
    saved = first.json()
    assert saved["status"] == "ready"
    assert saved["occurred_at"] is None
    assert saved["provenance"]["submitted_by"] == str(owner.id)
    replay = await client.post("/memory/ingest", json=capture_payload())
    assert replay.status_code == 200
    assert replay.json()["memory_id"] == saved["memory_id"]
    assert replay.json()["replayed"] is True
    conflicting = await client.post(
        "/memory/ingest", json=capture_payload(content="Different words")
    )
    assert conflicting.status_code == 409
    async with database() as session:
        assert len((await session.execute(select(TextMemory))).scalars().all()) == 1
        assert (
            len((await session.execute(select(TextMemoryRevision))).scalars().all())
            == 1
        )


async def test_search_cjk_escaped_wildcards_and_pagination(api):
    client, _, _ = api
    first = (
        await client.post(
            "/memory/ingest",
            json=capture_payload("first", "小王 and Alice: 100% original"),
        )
    ).json()
    await client.post(
        "/memory/ingest", json=capture_payload("second", "Bob likes coffee")
    )
    for query in ["小王", "Alice", "100%"]:
        response = await client.post("/memory/items/search", json={"query": query})
        assert response.status_code == 200, response.text
        assert [row["memory_id"] for row in response.json()["memories"]] == [
            first["memory_id"]
        ]
    assert (await client.post("/memory/items/search", json={"query": "_"})).json()[
        "memories"
    ] == []
    page1 = (await client.post("/memory/items/search", json={"limit": 1})).json()
    assert page1["next_cursor"]
    page2 = (
        await client.post(
            "/memory/items/search", json={"limit": 1, "cursor": page1["next_cursor"]}
        )
    ).json()
    assert page2["memories"][0]["memory_id"] == first["memory_id"]
    assert page2["next_cursor"] is None


async def test_every_read_and_write_is_owner_filtered(api):
    client, identity, owner = api
    first = (await client.post("/memory/ingest", json=capture_payload())).json()
    identity["user"] = AuthUser(id=uuid4(), subject="other-owner")
    memory_id = first["memory_id"]
    assert (await client.get(f"/memory/items/{memory_id}")).status_code == 404
    assert (await client.get(f"/memory/items/{memory_id}/revisions")).status_code == 404
    assert (
        await client.patch(
            f"/memory/items/{memory_id}",
            json={"expected_revision": 1, "content": "Attack"},
        )
    ).status_code == 404
    assert (
        await client.delete(f"/memory/items/{memory_id}?expected_revision=1")
    ).status_code == 404
    assert (await client.post("/memory/items/search", json={"query": "Alice"})).json()[
        "memories"
    ] == []
    assert (await client.get("/memory/changes")).json()["changes"] == []
    # Same operation key is independent for each owner.
    other = await client.post("/memory/ingest", json=capture_payload())
    assert other.status_code == 200
    assert other.json()["memory_id"] != memory_id
    identity["user"] = owner
    assert len((await client.get("/memory/changes")).json()["changes"]) == 1


async def test_correction_retains_original_and_rejects_stale_revision(api):
    client, _, _ = api
    first = (await client.post("/memory/ingest", json=capture_payload())).json()
    memory_id = first["memory_id"]
    corrected = await client.patch(
        f"/memory/items/{memory_id}",
        json={
            "expected_revision": 1,
            "content": "I met Alice yesterday.",
            "reason": "Correct the event description",
        },
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["revision"] == 2
    assert corrected.json()["original_content"] == first["content"]
    assert corrected.json()["content"] == "I met Alice yesterday."
    assert (
        await client.patch(
            f"/memory/items/{memory_id}",
            json={"expected_revision": 1, "content": "Overwrite"},
        )
    ).status_code == 409
    revisions = (await client.get(f"/memory/items/{memory_id}/revisions")).json()[
        "revisions"
    ]
    assert [revision["kind"] for revision in revisions] == ["created", "corrected"]
    assert revisions[0]["snapshot"]["content"] == first["content"]
    # Replaying the original operation returns the current corrected state.
    replay = await client.post("/memory/ingest", json=capture_payload())
    assert replay.json()["revision"] == 2
    assert replay.json()["replayed"] is True


async def test_delete_erases_revision_bodies_and_prevents_replay(api, database):
    client, _, _ = api
    first = (await client.post("/memory/ingest", json=capture_payload())).json()
    memory_id = first["memory_id"]
    deleted = await client.delete(f"/memory/items/{memory_id}?expected_revision=1")
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["status"] == "deleted"
    assert (await client.get(f"/memory/items/{memory_id}")).status_code == 404
    assert (await client.get(f"/memory/items/{memory_id}/revisions")).status_code == 404
    assert (await client.post("/memory/items/search", json={})).json()["memories"] == []
    assert (
        await client.post("/memory/ingest", json=capture_payload())
    ).status_code == 410
    changes = (await client.get("/memory/changes")).json()
    assert [change["kind"] for change in changes["changes"]] == ["created", "deleted"]
    assert all("content" not in change for change in changes["changes"])
    async with database() as session:
        memory = (await session.execute(select(TextMemory))).scalar_one()
        assert memory.original_content == "" and memory.content == ""
        assert memory.provenance == {} and memory.occurred_at is None
        revisions = (await session.execute(select(TextMemoryRevision))).scalars().all()
        assert all(revision.snapshot == {} for revision in revisions)


async def test_changes_cursor_paginates_without_other_owner_data(api):
    client, identity, owner = api
    await client.post("/memory/ingest", json=capture_payload("first"))
    identity["user"] = AuthUser(id=uuid4(), subject="second-owner")
    await client.post("/memory/ingest", json=capture_payload("other"))
    identity["user"] = owner
    await client.post("/memory/ingest", json=capture_payload("second"))
    first = (await client.get("/memory/changes?limit=1")).json()
    assert len(first["changes"]) == 1 and first["has_more"]
    second = (
        await client.get(f"/memory/changes?after={first['next_cursor']}&limit=1")
    ).json()
    assert len(second["changes"]) == 1 and not second["has_more"]
    assert second["next_cursor"] > first["next_cursor"]
    empty = (await client.get(f"/memory/changes?after={second['next_cursor']}")).json()
    assert empty["changes"] == [] and empty["next_cursor"] == second["next_cursor"]


async def test_parallel_duplicate_capture_is_atomic(database):
    owner_id = uuid4()
    payload = IngestTextMemoryRequest(**capture_payload()).model_dump(mode="json")

    async def capture():
        async with database() as session:
            memory, created = await capture_text(session, owner_id, payload)
            return memory.id, created

    results = await asyncio.gather(capture(), capture(), capture())
    assert len({memory_id for memory_id, _ in results}) == 1
    assert sum(created for _, created in results) == 1
    async with database() as session:
        assert (
            len((await session.execute(select(TextMemoryRevision))).scalars().all())
            == 1
        )


async def test_derived_sources_must_be_owned_and_undeleted(api):
    client, identity, owner = api
    source = (
        await client.post("/memory/ingest", json=capture_payload("source"))
    ).json()
    identity["user"] = AuthUser(id=uuid4(), subject="other-owner")
    request = {**capture_payload("derived"), "derived_from": [source["memory_id"]]}
    assert (await client.post("/memory/ingest", json=request)).status_code == 404
    identity["user"] = owner
    assert (await client.post("/memory/ingest", json=request)).status_code == 200


async def test_disabling_capture_does_not_hide_saved_records(api, monkeypatch):
    client, _, _ = api
    saved = (await client.post("/memory/ingest", json=capture_payload())).json()
    monkeypatch.setattr(
        routes,
        "get_settings",
        lambda: SimpleNamespace(
            text_capture_enabled=False, text_capture_max_chars=20_000
        ),
    )
    assert (await client.get(f"/memory/items/{saved['memory_id']}")).status_code == 200
    assert (
        len((await client.post("/memory/items/search", json={})).json()["memories"])
        == 1
    )
    assert (
        await client.post("/memory/ingest", json=capture_payload("new"))
    ).status_code == 403
    assert (
        await client.patch(
            f"/memory/items/{saved['memory_id']}",
            json={"expected_revision": 1, "content": "Changed"},
        )
    ).status_code == 403


async def test_owner_write_lock_prevents_change_cursor_commit_gaps(
    database, monkeypatch
):
    from app import text_memories as service

    owner_id = uuid4()
    initial = IngestTextMemoryRequest(**capture_payload("initial")).model_dump(
        mode="json"
    )
    async with database() as session:
        await capture_text(session, owner_id, initial)
    first_locked = asyncio.Event()
    release_first = asyncio.Event()
    second_started = asyncio.Event()
    original_lock = service._lock_owner

    async def controlled_lock(session, user_id):
        if asyncio.current_task().get_name() == "second-writer":
            second_started.set()
        await original_lock(session, user_id)
        if asyncio.current_task().get_name() == "first-writer":
            first_locked.set()
            await release_first.wait()

    monkeypatch.setattr(service, "_lock_owner", controlled_lock)

    async def capture(key):
        payload = IngestTextMemoryRequest(**capture_payload(key)).model_dump(
            mode="json"
        )
        async with database() as session:
            return await capture_text(session, owner_id, payload)

    first = asyncio.create_task(capture("first"), name="first-writer")
    await asyncio.wait_for(first_locked.wait(), timeout=5)
    second = asyncio.create_task(capture("second"), name="second-writer")
    await asyncio.wait_for(second_started.wait(), timeout=5)
    try:
        # Give the competing connection a chance to finish if locking is broken.
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(asyncio.shield(second), timeout=0.1)
    finally:
        release_first.set()
    first_result, second_result = await asyncio.gather(first, second)
    async with database() as session:
        changes = list(
            (
                await session.execute(
                    select(TextMemoryRevision)
                    .where(TextMemoryRevision.user_id == owner_id)
                    .order_by(TextMemoryRevision.change_id)
                )
            )
            .scalars()
            .all()
        )
    assert [row.memory_id for row in changes] == [
        changes[0].memory_id,
        first_result[0].id,
        second_result[0].id,
    ]
