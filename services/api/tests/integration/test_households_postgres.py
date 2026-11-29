"""Household membership and revocable sharing grants on disposable PostgreSQL."""

import os
from unittest.mock import AsyncMock
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from app import access
from app.routes import timeline as timeline_routes
from app.auth import AuthUser, get_current_user
from app.db.household_models import ResourceGrant
from app.db.models import Base, DataConnection, DerivedArtifact, ProcessedContext, SourceItem, User
from app.db.session import get_session
from app.db.text_memory_models import TextMemory
from app.main import app
from app.storage_access import require_owned_download
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

NOW = datetime(2026, 11, 1, 12, tzinfo=UTC)
DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")


@pytest.fixture
async def database():
    schema = f"test_households_{uuid4().hex}"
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
async def people(database):
    alice, bob, carol = uuid4(), uuid4(), uuid4()
    async with database() as session:
        session.add_all([User(id=alice), User(id=bob), User(id=carol)])
        await session.commit()
    return alice, bob, carol


@pytest.fixture
async def api(database):
    current = {"user": None}

    async def session():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            def act_as(user_id, **extra):
                current["user"] = AuthUser(id=user_id, subject=str(user_id), **extra)
                return client
            yield act_as
    finally:
        app.dependency_overrides.clear()


async def _household_of(api, admin_id, member_id):
    client = api(admin_id)
    assert (await client.post("/households", json={"name": "Home"})).status_code == 200
    code = (await client.post("/households/invitations")).json()["code"]
    joined = await api(member_id).post("/households/join", json={"code": code})
    assert joined.status_code == 200, joined.text


async def _media(database, owner):
    item, single, episode = uuid4(), uuid4(), uuid4()
    async with database() as session:
        session.add(SourceItem(id=item, user_id=owner, storage_key=f"users/{owner}/uploads/a.jpg", item_type="photo"))
        await session.flush()
        session.add_all([
            DerivedArtifact(user_id=owner, source_item_id=item, artifact_type="preview_image",
                            storage_key=f"users/{owner}/previews/a.jpg", payload={}, producer="test",
                            producer_version="1", input_fingerprint="x"),
            ProcessedContext(id=single, user_id=owner, context_type="activity_context", title="Beach",
                             summary="At the beach", source_item_ids=[item], is_episode=False,
                             vector_text="beach", processor_versions={}, event_time_utc=NOW),
            ProcessedContext(id=episode, user_id=owner, context_type="activity_context", title="Day",
                             summary="Whole day", source_item_ids=[item, uuid4()], is_episode=True,
                             vector_text="day", processor_versions={}, event_time_utc=NOW),
        ])
        await session.commit()
    return item, single, episode


async def _visible(database, model, viewer, resource_id):
    async with database() as session:
        row = await session.execute(select(model.id).where(model.id == resource_id, access.readable(model, viewer)))
        return row.scalar_one_or_none() is not None


async def test_shared_photo_is_visible_to_members_only_until_revoked(api, database, people):
    alice, bob, carol = people
    await _household_of(api, alice, bob)
    item, single, episode = await _media(database, alice)
    assert not await _visible(database, SourceItem, bob, item)

    grant = await api(alice).post("/memory/grants", json={"resource_type": "source_item", "resource_id": str(item)})
    assert grant.status_code == 200, grant.text
    assert await _visible(database, SourceItem, bob, item)
    assert await _visible(database, ProcessedContext, bob, single)
    assert not await _visible(database, ProcessedContext, bob, episode)
    assert not await _visible(database, SourceItem, carol, item)
    async with database() as session:
        await require_owned_download(session, bob, f"users/{alice}/previews/a.jpg")

    revoked = await api(alice).delete(f"/memory/grants/{grant.json()['grant_id']}")
    assert revoked.status_code == 200
    assert not await _visible(database, SourceItem, bob, item)
    assert not await _visible(database, ProcessedContext, bob, single)
    async with database() as session:
        with pytest.raises(HTTPException):
            await require_owned_download(session, bob, f"users/{alice}/previews/a.jpg")


async def test_shared_photo_detail_pages_open_for_members_until_revoked(api, database, people, monkeypatch):
    """The pages a phone opens, not just the policy: found when a member could download but not open a share."""
    monkeypatch.setattr(timeline_routes, "get_storage_provider", lambda: type("Signer", (), {
        "get_presigned_download": staticmethod(lambda key, ttl: {"url": f"https://signed.test/{key}"})})())
    alice, bob, carol = people
    await _household_of(api, alice, bob)
    item, single, episode = await _media(database, alice)
    for viewer in (bob, carol):
        assert (await api(viewer).get(f"/timeline/items/{item}")).status_code == 404
        assert (await api(viewer).get(f"/memory/context/{single}")).status_code == 404

    grant = await api(alice).post("/memory/grants", json={"resource_type": "source_item", "resource_id": str(item)})
    assert grant.status_code == 200, grant.text
    detail = await api(bob).get(f"/timeline/items/{item}")
    assert detail.status_code == 200, detail.text
    assert [c["title"] for c in detail.json().get("contexts", [])] == ["Beach"]  # the episode stays private
    assert (await api(bob).get(f"/memory/context/{single}")).status_code == 200
    assert (await api(bob).get(f"/memory/context/{episode}")).status_code == 404
    assert (await api(carol).get(f"/timeline/items/{item}")).status_code == 404
    # Shared means readable, never deletable by the member.
    assert (await api(bob).delete(f"/timeline/items/{item}")).status_code == 404

    await api(alice).delete(f"/memory/grants/{grant.json()['grant_id']}")
    assert (await api(bob).get(f"/timeline/items/{item}")).status_code == 404
    assert (await api(bob).get(f"/memory/context/{single}")).status_code == 404
    assert (await api(alice).get(f"/timeline/items/{item}")).status_code == 200


async def test_shared_legacy_google_media_does_not_expose_the_owners_url_or_token(
    api, database, people, monkeypatch,
):
    alice, bob, _ = people
    await _household_of(api, alice, bob)
    connection_id, item_id = uuid4(), uuid4()
    remote_url = "https://photos.example.test/legacy-item?secret=fixture"
    token = AsyncMock(return_value="fixture-provider-token")
    monkeypatch.setattr(timeline_routes, "get_valid_access_token", token)
    monkeypatch.setattr(timeline_routes, "get_storage_provider", lambda: object())
    async with database() as session:
        session.add(DataConnection(id=connection_id, user_id=alice, provider="google_photos"))
        await session.flush()
        session.add(SourceItem(
            id=item_id, user_id=alice, connection_id=connection_id, provider="google_photos",
            storage_key=remote_url, item_type="photo", content_type="image/jpeg",
            processing_status="completed",
        ))
        await session.commit()

    shared = await api(alice).post("/memory/grants", json={
        "resource_type": "source_item", "resource_id": str(item_id),
    })
    assert shared.status_code == 200
    for path in (f"/timeline/items/{item_id}", "/timeline/", "/timeline/items"):
        response = await api(bob).get(path)
        assert response.status_code == 200, response.text
        assert str(item_id) in response.text
        assert remote_url not in response.text and "fixture-provider-token" not in response.text
    token.assert_not_awaited()

    owned = await api(alice).get(f"/timeline/items/{item_id}")
    assert owned.json()["download_url"] == f"{remote_url}&access_token=fixture-provider-token"
    token.assert_awaited_once()


async def test_sharing_episode_context_does_not_grant_private_originals(api, database, people, monkeypatch):
    alice, bob, _ = people
    await _household_of(api, alice, bob)
    item, _, episode = await _media(database, alice)
    monkeypatch.setattr(timeline_routes, "get_storage_provider", lambda: object())
    async with database() as session:
        context = await session.get(ProcessedContext, episode)
        context.processor_versions = {"episode_id": str(episode)}
        await session.commit()

    shared = await api(alice).post("/memory/grants", json={
        "resource_type": "processed_context", "resource_id": str(episode),
    })
    assert shared.status_code == 200
    detail = await api(bob).get(f"/timeline/episodes/{episode}")
    assert detail.status_code == 200 and detail.json()["items"] == []
    assert detail.json()["source_item_ids"] == []
    context = await api(bob).get(f"/memory/context/{episode}")
    assert context.status_code == 200 and context.json()["source_item_ids"] == []
    assert (await api(bob).get(f"/timeline/items/{item}")).status_code == 404


async def test_leaving_the_household_ends_visibility_in_both_directions(api, database, people):
    alice, bob, _ = people
    await _household_of(api, alice, bob)
    item, _, _ = await _media(database, alice)
    await api(alice).post("/memory/grants", json={"resource_type": "source_item", "resource_id": str(item)})
    assert await _visible(database, SourceItem, bob, item)
    assert (await api(bob).delete(f"/households/members/{bob}")).status_code == 200
    assert not await _visible(database, SourceItem, bob, item)


async def test_members_cannot_share_or_change_what_they_do_not_own(api, database, people):
    alice, bob, _ = people
    await _household_of(api, alice, bob)
    item, _, _ = await _media(database, alice)
    response = await api(bob).post("/memory/grants", json={"resource_type": "source_item", "resource_id": str(item)})
    assert response.status_code == 404
    await api(alice).post("/memory/grants", json={"resource_type": "source_item", "resource_id": str(item)})
    async with database() as session:
        row = await session.execute(select(SourceItem.id).where(SourceItem.id == item, access.writable(SourceItem, bob)))
        assert row.scalar_one_or_none() is None


async def test_sharing_requires_an_interactive_session(api, database, people):
    alice, bob, _ = people
    await _household_of(api, alice, bob)
    item, _, _ = await _media(database, alice)
    client = api(alice, credential_type="api_key", claims={"api_key_id": "k", "scopes": ["write"]})
    response = await client.post("/memory/grants", json={"resource_type": "source_item", "resource_id": str(item)})
    assert response.status_code == 403


async def test_sharing_needs_a_household_and_is_idempotent(api, database, people):
    alice, bob, _ = people
    item, _, _ = await _media(database, alice)
    alone = await api(alice).post("/memory/grants", json={"resource_type": "source_item", "resource_id": str(item)})
    assert alone.status_code == 409
    await _household_of(api, alice, bob)
    first = await api(alice).post("/memory/grants", json={"resource_type": "source_item", "resource_id": str(item)})
    second = await api(alice).post("/memory/grants", json={"resource_type": "source_item", "resource_id": str(item)})
    assert first.json()["grant_id"] == second.json()["grant_id"]
    async with database() as session:
        grants = (await session.execute(select(ResourceGrant))).scalars().all()
        assert len(grants) == 1


async def test_shared_text_memory_is_readable_but_not_writable_by_member(api, database, people):
    alice, bob, _ = people
    await _household_of(api, alice, bob)
    memory_id = uuid4()
    async with database() as session:
        session.add(TextMemory(id=memory_id, user_id=alice, idempotency_key="k", request_fingerprint="f",
                               original_content="We adopted a cat", content="We adopted a cat",
                               provenance={}, visibility="private", revision=1))
        await session.commit()
    assert (await api(bob).get(f"/memory/items/{memory_id}")).status_code == 404
    await api(alice).post("/memory/grants", json={"resource_type": "text_memory", "resource_id": str(memory_id)})
    shared = await api(bob).get(f"/memory/items/{memory_id}")
    assert shared.status_code == 200
    assert shared.json()["content"] == "We adopted a cat"


async def test_invitations_are_single_use_and_one_household_per_person(api, database, people):
    alice, bob, carol = people
    client = api(alice)
    await client.post("/households", json={"name": "Home"})
    code = (await client.post("/households/invitations")).json()["code"]
    assert (await api(bob).post("/households/join", json={"code": code})).status_code == 200
    assert (await api(carol).post("/households/join", json={"code": code})).status_code == 404
    assert (await api(bob).post("/households", json={"name": "Second"})).status_code == 409
    members = (await api(bob).get("/households/me")).json()["members"]
    assert {m["user_id"] for m in members} == {str(alice), str(bob)}
    assert (await api(bob).post("/households/invitations")).status_code == 403
    assert (await api(carol).get("/households/me")).json() == {"household": None, "members": []}
