"""Media from before the change log appears in the change feed after upgrading.

Items created before migration 018 have no change rows, so an assistant
following the change cursor never learns about the existing archive. The
backfill gives each such item the rows v0.2 would have written ("created",
then "processed" once analysis finished), once, and never for deleted items.
"""

import os
from datetime import datetime
from uuid import uuid4

import pytest
from app.auth import AuthUser
from app.db import migrator
from app.routes.text_memories import get_text_memory_changes
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")
BACKFILL = "027_backfill_media_changes.sql"


@pytest.fixture
async def engine():
    schema = f"test_feed_{uuid4().hex}"
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto" WITH SCHEMA public'))
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    value = create_async_engine(DATABASE_URL, poolclass=NullPool,
                                connect_args={"server_settings": {"search_path": f"{schema},public"}})
    try:
        yield value
    finally:
        await value.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


async def _changes(engine, item_id):
    async with engine.connect() as connection:
        rows = await connection.execute(text(
            "SELECT kind FROM memory_changes WHERE resource_type = 'source_item' AND resource_id = :id ORDER BY change_id"
        ), {"id": item_id})
        return [row.kind for row in rows]


async def test_existing_media_enters_the_change_feed_once(engine, monkeypatch):
    every = list(migrator._migration_files())
    assert BACKFILL in [path.name for path in every]
    monkeypatch.setattr(migrator, "_migration_files", lambda: [p for p in every if p.name < BACKFILL])
    await migrator.run_migrations(engine)

    owner, done, waiting, recent = uuid4(), uuid4(), uuid4(), uuid4()
    async with engine.begin() as connection:
        await connection.execute(text("INSERT INTO users (id) VALUES (:id)"), {"id": owner})
        for item_id, status, created in ((done, "completed", "2025-06-01T10:00:00Z"),
                                         (waiting, "pending", "2025-06-02T10:00:00Z"),
                                         (recent, "completed", "2026-11-28T10:00:00Z")):
            await connection.execute(text(
                "INSERT INTO source_items (id, user_id, storage_key, item_type, processing_status, created_at, updated_at)"
                " VALUES (:id, :owner, :key, 'photo', :status, :created, :created)"
            ), {"id": item_id, "owner": owner, "key": f"users/{owner}/{item_id}.jpg", "status": status,
                "created": datetime.fromisoformat(created)})
        # Uploaded after the change log existed: it already has its rows.
        await connection.execute(text(
            "INSERT INTO memory_changes (user_id, resource_type, resource_id, kind) VALUES"
            " (:owner, 'source_item', :id, 'created'), (:owner, 'source_item', :id, 'processed')"
        ), {"owner": owner, "id": recent})

    monkeypatch.setattr(migrator, "_migration_files", lambda: every)
    assert await migrator.run_migrations(engine) == [BACKFILL]

    assert await _changes(engine, done) == ["created", "processed"]
    assert await _changes(engine, waiting) == ["created"]
    assert await _changes(engine, recent) == ["created", "processed"]  # not duplicated
    async with engine.connect() as connection:
        owners = (await connection.execute(text("SELECT DISTINCT user_id FROM memory_changes"))).scalars().all()
        order = (await connection.execute(text(
            "SELECT resource_id FROM memory_changes WHERE kind = 'created' ORDER BY change_id"))).scalars().all()
    assert owners == [owner]
    # Cursors already handed out keep their meaning: backfilled rows are appended after
    # existing ones, oldest item first.
    assert order[1:] == [done, waiting]

    # What an assistant reading the feed from the start (MCP get_changes, GET /changes) now sees.
    async with async_sessionmaker(engine)() as session:
        feed = await get_text_memory_changes(user=AuthUser(id=owner, subject=str(owner)), session=session,
                                             after=0, limit=100)
    seen = {(c.resource_id, c.kind) for c in feed.changes if c.resource_type == "source_item"}
    assert {(done, "created"), (done, "processed"), (waiting, "created")} <= seen

    # Running the backfill again (e.g. a restore that replays it) adds nothing.
    async with engine.begin() as connection:
        await connection.execute(text((migrator.MIGRATIONS_DIR / BACKFILL).read_text()))
    assert await _changes(engine, done) == ["created", "processed"]
