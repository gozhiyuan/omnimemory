"""Generic JSON/Markdown export of the owner's own library (real PostgreSQL)."""

import io
import json
import os
import zipfile
from datetime import UTC, date, datetime
from uuid import uuid4

import httpx
import pytest
from app.auth import AuthUser, get_current_user
from app.db.household_models import Household, HouseholdMember, ResourceGrant
from app.db.models import Base, ChatMessage, ChatSession, DailySummary, ProcessedContext, SourceItem, User
from app.db.session import get_session
from app.db.text_memory_models import TextMemory
from app.main import app
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")
NOON = datetime(2026, 11, 1, 20, tzinfo=UTC)  # 12:00 in Los Angeles


@pytest.fixture
async def database():
    schema = f"test_export_{uuid4().hex}"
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


async def _library(database):
    alice, bob = uuid4(), uuid4()
    item, shared, memory, gone = uuid4(), uuid4(), uuid4(), uuid4()
    async with database() as session:
        session.add_all([User(id=alice), User(id=bob)])
        await session.flush()
        house = Household(name="Home")
        session.add(house)
        await session.flush()
        session.add_all([
            HouseholdMember(household_id=house.id, user_id=alice, role="admin"),
            HouseholdMember(household_id=house.id, user_id=bob, role="member"),
            SourceItem(id=item, user_id=alice, storage_key=f"users/{alice}/uploads/a.jpg", item_type="photo",
                       content_type="image/jpeg", event_time_utc=NOON, event_time_source="exif"),
            SourceItem(id=shared, user_id=bob, storage_key=f"users/{bob}/uploads/b.jpg", item_type="photo",
                       event_time_utc=NOON),
        ])
        await session.flush()
        session.add_all([
            ResourceGrant(owner_id=bob, household_id=house.id, resource_type="source_item", resource_id=shared),
            ProcessedContext(user_id=alice, context_type="activity_context", title="Beach day",
                             summary="Walked along Ocean Beach", source_item_ids=[item], is_episode=False,
                             vector_text="beach", processor_versions={"edited_by_user": True}, event_time_utc=NOON),
            TextMemory(id=memory, user_id=alice, idempotency_key="m", request_fingerprint="f",
                       original_content="Mia said the waves were huge", content="Mia said the waves were huge",
                       provenance={"source_app": "ChatGPT", "content_form": "user_quote"}, occurred_at=NOON),
            TextMemory(id=gone, user_id=alice, idempotency_key="g", request_fingerprint="g", original_content="",
                       content="", provenance={}, deleted_at=NOON, revision=2),
            DailySummary(user_id=alice, summary_date=date(2026, 11, 1), summary="A calm beach day",
                         summary_metadata={}),
        ])
        chat = ChatSession(user_id=alice, title="Weekend plans")
        session.add(chat)
        await session.flush()
        session.add(ChatMessage(session_id=chat.id, user_id=alice, role="user", content="What did I do Saturday?"))
        await session.commit()
    return alice, item, shared, memory, gone


async def test_export_contains_own_library_as_json_markdown_and_attachment_manifest(database):
    alice, item, shared, memory, gone = await _library(database)

    async def session():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id=alice, subject="alice")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.get("/memory/export", params={"timezone": "America/Los_Angeles"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "application/zip"
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    names = set(archive.namelist())
    assert {"export.json", "attachments.json", "README.md", "days/2026-11-01.md"} <= names

    data = json.loads(archive.read("export.json"))
    assert data["format"] == "omnimemory-export/1"
    assert [i["id"] for i in data["source_items"]] == [str(item)]  # shared-from-Bob excluded
    assert [m["id"] for m in data["text_memories"]] == [str(memory)]  # deleted excluded
    assert data["text_memories"][0]["provenance"]["content_form"] == "user_quote"
    assert data["contexts"][0]["edited_by_user"] is True
    assert data["legacy"]["daily_summaries"][0]["summary"] == "A calm beach day"
    assert data["legacy"]["chats"][0]["messages"][0]["content"] == "What did I do Saturday?"
    attachments = json.loads(archive.read("attachments.json"))
    assert attachments == [{"source_item_id": str(item), "storage_key": f"users/{alice}/uploads/a.jpg",
                            "content_type": "image/jpeg", "item_type": "photo"}]

    day = archive.read("days/2026-11-01.md").decode()
    assert "Walked along Ocean Beach" in day and "Mia said the waves were huge" in day
    assert "(user quote, ChatGPT)" in day and str(item) in day
