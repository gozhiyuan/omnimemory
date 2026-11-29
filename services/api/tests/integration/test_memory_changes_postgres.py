"""The unified media/text change log on disposable PostgreSQL."""

import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from app.auth import AuthUser, get_current_user
from app import jobs as jobs_module
from app.changes import lock_owner, record_change
from app.db.change_models import MemoryChange
from app.db.models import Base, SourceItem, User
from app.db.session import get_session
from app.db.storage_models import UploadObject
from app.main import app
from app.routes import text_memories as text_routes
from app.routes import timeline as timeline_module
from app.routes import upload as upload_module
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")
MIGRATIONS = Path(__file__).resolve().parents[2] / "migrations"


async def _schema_engine(schema):
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    await admin.dispose()
    return create_async_engine(
        DATABASE_URL, poolclass=NullPool, connect_args={"server_settings": {"search_path": schema}}
    )


async def _drop(schema, engine):
    await engine.dispose()
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
    await admin.dispose()


async def _run_sql(connection, name):
    for statement in (MIGRATIONS / name).read_text().split(";"):
        if statement.strip():
            await connection.exec_driver_sql(statement)


@pytest.fixture
async def database():
    schema = f"test_changes_{uuid4().hex}"
    engine = await _schema_engine(schema)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await _drop(schema, engine)


@pytest.fixture
async def client(database, monkeypatch):
    owner = AuthUser(id=uuid4(), subject="owner")

    async def session():
        async with database() as current:
            yield current

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_user] = lambda: owner
    monkeypatch.setattr(text_routes, "get_settings", lambda: SimpleNamespace(
        text_capture_enabled=True, text_capture_max_chars=20_000,
    ))
    monkeypatch.setattr(jobs_module.celery_app, "send_task", lambda *a, **k: SimpleNamespace(id="task"))
    monkeypatch.setattr(timeline_module.celery_app, "send_task", lambda *a, **k: SimpleNamespace(id="task"))
    monkeypatch.setattr(timeline_module, "get_storage_provider", lambda: SimpleNamespace(delete=lambda *a, **k: None))
    monkeypatch.setattr(timeline_module, "delete_context_embeddings", lambda *a, **k: None)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
            yield http, owner
    finally:
        app.dependency_overrides.clear()


async def test_text_and_media_changes_share_one_ordered_feed(client, database):
    http, owner = client
    saved = (await http.post("/memory/ingest", json={"idempotency_key": "t-1", "content": "Lunch with Alice"})).json()

    key = f"users/{owner.id}/uploads/photo.jpg"
    async with database() as session:
        session.add(UploadObject(storage_key=key, user_id=owner.id, purpose="uploads", content_type="image/jpeg"))
        await session.commit()
    ingested = (await http.post("/upload/ingest", json={"storage_key": key, "item_type": "photo"})).json()

    feed = (await http.get("/memory/changes")).json()
    assert [(c["resource_type"], c["kind"]) for c in feed["changes"]] == [
        ("text_memory", "created"), ("source_item", "created"),
    ]
    assert feed["changes"][0]["resource_id"] == saved["memory_id"]
    assert feed["changes"][0]["memory_id"] == saved["memory_id"]
    assert feed["changes"][1]["resource_id"] == ingested["item_id"]
    assert feed["changes"][1]["memory_id"] is None


async def test_media_deletion_is_recorded_without_body(client, database):
    http, owner = client
    item_id = uuid4()
    async with database() as session:
        session.add(User(id=owner.id))
        await session.flush()
        session.add(SourceItem(id=item_id, user_id=owner.id, storage_key="k/1.jpg", item_type="photo"))
        await session.commit()
    response = await http.delete(f"/timeline/items/{item_id}")
    assert response.status_code in (200, 204)
    feed = (await http.get("/memory/changes")).json()["changes"]
    assert [(c["resource_type"], c["resource_id"], c["kind"]) for c in feed] == [
        ("source_item", str(item_id), "deleted"),
    ]


async def test_feed_never_includes_another_owners_changes(client, database):
    http, owner = client
    other = uuid4()
    async with database() as session:
        await lock_owner(session, other)
        await record_change(session, other, "source_item", uuid4(), "created")
        await session.commit()
    assert (await http.get("/memory/changes")).json()["changes"] == []


async def test_migration_backfills_text_revisions_and_keeps_cursors():
    schema = f"test_changes_migration_{uuid4().hex}"
    engine = await _schema_engine(schema)
    try:
        async with engine.begin() as connection:
            await connection.run_sync(lambda sync: User.__table__.create(sync))
            await _run_sql(connection, "015_selective_text_memories.sql")
            owner, memory = uuid4(), uuid4()
            await connection.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": owner})
            await connection.execute(text(
                "INSERT INTO text_memories (id, user_id, idempotency_key, request_fingerprint, original_content, content, provenance) "
                "VALUES (:id, :owner, 'k', 'f', 'body', 'body', '{}')"
            ), {"id": memory, "owner": owner})
            await connection.execute(text(
                "INSERT INTO text_memory_revisions (change_id, memory_id, user_id, revision, kind, snapshot) "
                "VALUES (41, :id, :owner, 1, 'created', '{}')"
            ), {"id": memory, "owner": owner})
            await _run_sql(connection, "018_memory_changes.sql")
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            rows = (await session.execute(select(MemoryChange))).scalars().all()
            assert [(r.change_id, r.resource_type, r.resource_id, r.kind) for r in rows] == [
                (41, "text_memory", memory, "created"),
            ]
            await lock_owner(session, owner)
            change = await record_change(session, owner, "text_memory", memory, "corrected", revision=2)
            await session.commit()
            assert change.change_id > 41
    finally:
        await _drop(schema, engine)
