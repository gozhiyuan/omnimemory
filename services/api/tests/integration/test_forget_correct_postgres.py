"""Forgetting without resurrection, and corrections that survive and propagate."""

import os
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from app import forgetting
from app.auth import AuthUser, get_current_user
from app.db.change_models import MemoryChange
from app.db.household_models import Household, HouseholdMember, ResourceGrant
from app.db.models import Base, ProcessedContext, SourceItem, User
from app.db.session import get_session
from app.main import app
from app.pipeline import steps
from app.routes import timeline as timeline_module
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")
NOON = datetime(2026, 11, 1, 12, tzinfo=UTC)


@pytest.fixture
async def database():
    schema = f"test_forget_{uuid4().hex}"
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
def side_effects(monkeypatch):
    calls = SimpleNamespace(tasks=[], upserts=[], deletes=[])
    monkeypatch.setattr(timeline_module.celery_app, "send_task", lambda name, args=None, **k: calls.tasks.append(name))
    monkeypatch.setattr(timeline_module, "upsert_context_embeddings", lambda contexts: calls.upserts.append([c.id for c in contexts]))
    monkeypatch.setattr(timeline_module, "delete_context_embeddings", lambda ids: calls.deletes.append(list(ids)))
    monkeypatch.setattr(timeline_module, "get_storage_provider", lambda: SimpleNamespace(delete=lambda key: None))
    return calls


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


async def _photo(database, *, provider="google_photos", external_id="media-1"):
    owner, item_id, context_id = uuid4(), uuid4(), uuid4()
    async with database() as session:
        session.add(User(id=owner))
        await session.flush()
        session.add(SourceItem(id=item_id, user_id=owner, storage_key=f"users/{owner}/g/{external_id}.jpg",
                               item_type="photo", provider=provider, external_id=external_id,
                               event_time_utc=NOON, event_time_source="exif"))
        await session.flush()
        session.add(ProcessedContext(id=context_id, user_id=owner, context_type="activity_context",
                                     title="Beach", summary="At the beach", source_item_ids=[item_id],
                                     is_episode=False, vector_text="beach", processor_versions={},
                                     event_time_utc=NOON))
        await session.commit()
    return owner, item_id, context_id


async def test_forgotten_import_is_not_recreated_until_owner_allows_it(api, database, side_effects):
    owner, item_id, _ = await _photo(database)
    assert (await api(owner).delete(f"/timeline/items/{item_id}")).status_code == 200
    async with database() as session:
        assert await forgetting.is_forgotten(session, owner, "google_photos", "media-1")
        assert not await forgetting.is_forgotten(session, uuid4(), "google_photos", "media-1")
    listed = (await api(owner).get("/memory/forgotten-imports")).json()["imports"]
    assert [(i["provider"], i["external_id"]) for i in listed] == [("google_photos", "media-1")]

    key = api(owner, credential_type="api_key", claims={"api_key_id": "k", "scopes": ["write"]})
    blocked = await key.delete("/memory/forgotten-imports", params={"provider": "google_photos", "external_id": "media-1"})
    assert blocked.status_code == 403
    allowed = await api(owner).delete("/memory/forgotten-imports", params={"provider": "google_photos", "external_id": "media-1"})
    assert allowed.status_code == 200
    async with database() as session:
        assert not await forgetting.is_forgotten(session, owner, "google_photos", "media-1")


async def test_reprocessing_keeps_human_corrected_contexts(api, database, side_effects):
    owner, item_id, context_id = await _photo(database)
    corrected = await api(owner).patch(f"/timeline/contexts/{context_id}", json={"summary": "At Ocean Beach with Mia"})
    assert corrected.status_code == 200, corrected.text
    assert side_effects.upserts == [[context_id]]
    async with database() as session:
        item = await session.get(SourceItem, item_id)
        removed, kept_types = await steps.delete_replaceable_contexts(session, item)
        await session.commit()
        assert removed == [] and kept_types == {"activity_context"}
        context = await session.get(ProcessedContext, context_id)
        assert context.summary == "At Ocean Beach with Mia"
        assert context.processor_versions["edited_by_user"] is True
        changes = (await session.execute(select(MemoryChange.resource_type, MemoryChange.kind))).all()
        assert ("processed_context", "corrected") in changes


async def test_event_time_correction_propagates_and_survives_reprocessing(api, database, side_effects):
    owner, item_id, context_id = await _photo(database)
    later = "2026-11-01T18:30:00-08:00"
    response = await api(owner).patch(f"/timeline/items/{item_id}", json={"event_time": later})
    assert response.status_code == 200, response.text
    expected = datetime.fromisoformat(later).astimezone(UTC)
    async with database() as session:
        item = await session.get(SourceItem, item_id)
        assert item.event_time_utc == expected and item.event_time_source == "manual"
        context = await session.get(ProcessedContext, context_id)
        assert context.event_time_utc == expected
        kinds = (await session.execute(select(MemoryChange.resource_type, MemoryChange.kind))).all()
        assert ("source_item", "corrected") in kinds
    assert side_effects.upserts == [[context_id]]
    assert "episodes.update_for_item" in side_effects.tasks


async def test_only_owners_correct(api, database, side_effects):
    owner, item_id, context_id = await _photo(database)
    stranger = uuid4()
    assert (await api(stranger).patch(f"/timeline/items/{item_id}", json={"event_time": "2026-11-01T10:00:00Z"})).status_code == 404
    assert (await api(stranger).patch(f"/timeline/contexts/{context_id}", json={"title": "x"})).status_code == 404
    naive = await api(owner).patch(f"/timeline/items/{item_id}", json={"event_time": "2026-11-01T10:00:00"})
    assert naive.status_code == 422


async def test_item_detail_tells_the_owner_what_they_can_correct(api, database, side_effects):
    owner, item_id, context_id = await _photo(database)
    detail = (await api(owner).get(f"/timeline/items/{item_id}")).json()
    assert detail["can_edit"] is True and detail["event_time_source"] == "exif"
    assert [(c["id"], c["edited"], c["editable"]) for c in detail["contexts"]] == [(str(context_id), False, True)]

    await api(owner).patch(f"/timeline/contexts/{context_id}", json={"title": "Ocean Beach"})
    await api(owner).patch(f"/timeline/items/{item_id}", json={"event_time": "2026-11-01T18:30:00-08:00"})
    detail = (await api(owner).get(f"/timeline/items/{item_id}")).json()
    assert detail["event_time_source"] == "manual"
    assert detail["captured_at"].startswith("2026-11-02T02:30:00")
    assert [(c["title"], c["edited"]) for c in detail["contexts"]] == [("Ocean Beach", True)]


async def test_a_household_member_sees_a_shared_item_as_read_only(api, database, side_effects):
    owner, item_id, _ = await _photo(database)
    member = uuid4()
    async with database() as session:
        session.add(User(id=member))
        house = Household(name="Home")
        session.add(house)
        await session.flush()
        session.add_all([HouseholdMember(household_id=house.id, user_id=owner, role="admin"),
                         HouseholdMember(household_id=house.id, user_id=member, role="member")])
        await session.flush()
        session.add(ResourceGrant(owner_id=owner, household_id=house.id, resource_type="source_item", resource_id=item_id))
        await session.commit()
    detail = (await api(member).get(f"/timeline/items/{item_id}")).json()
    assert detail["can_edit"] is False
    assert detail["contexts"] and all(c["editable"] is False for c in detail["contexts"])


async def test_google_photos_picker_skips_forgotten_media_without_downloading(database, monkeypatch):
    from app.tasks import google_photos

    owner = uuid4()
    async with database() as session:
        session.add(User(id=owner))
        await session.flush()
        await forgetting.remember_forgotten(session, owner, "google_photos", "media-9")
        await session.commit()

    def no_network(*args, **kwargs):
        raise AssertionError("Forgotten media must not be fetched")

    monkeypatch.setattr(google_photos, "isolated_session", lambda: database())
    monkeypatch.setattr(google_photos, "fetch_picker_media_item", no_network)
    monkeypatch.setattr(google_photos.httpx, "AsyncClient", no_network)
    connection = SimpleNamespace(id=uuid4(), user_id=owner)
    item = {"id": "media-9", "mediaFile": {"baseUrl": "https://example.invalid/x", "mimeType": "image/jpeg"}}
    assert await google_photos._ingest_media_item(connection, item, "token", "picker") is None
    async with database() as session:
        assert (await session.execute(select(SourceItem))).scalars().all() == []
