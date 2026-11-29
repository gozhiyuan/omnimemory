"""Run actual object-authorization SQL in an isolated PostgreSQL schema.

Set OMNIMEMORY_TEST_DATABASE_URL to an expendable postgresql+asyncpg URL.
The fixture creates and drops only a random schema within that database.
"""

import os
from types import SimpleNamespace
from uuid import uuid4

import pytest
import pytest_asyncio
from app.auth import AuthUser, get_current_user
from app.celery_app import celery_app
from app.config import get_settings
from app.db.models import (
    Base,
    ChatAttachment,
    ChatSession,
    DerivedArtifact,
    Device,
    SourceItem,
    User,
)
from app.db.session import get_session
from app.db.storage_models import UploadObject
from app.main import app
from app.routes import devices as devices_module
from app.routes import upload as upload_module
from app.storage_access import require_owned_download, require_owned_ingest
from fastapi import HTTPException
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from tests.helpers import FakeStorage

DATABASE_URL = os.environ.get("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="An expendable PostgreSQL URL is required")


@pytest_asyncio.fixture
async def storage_session():
    schema = f"storage_auth_test_{uuid4().hex}"
    admin_engine = create_async_engine(DATABASE_URL)
    async with admin_engine.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(DATABASE_URL, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine, expire_on_commit=False) as session:
            yield session
    finally:
        await engine.dispose()
        async with admin_engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin_engine.dispose()


@pytest.mark.asyncio
async def test_originals_derivatives_attachments_and_reservations_are_private(storage_session):
    session = storage_session
    owner, other = uuid4(), uuid4()
    own_item_id, other_item_id, chat_id = uuid4(), uuid4(), uuid4()
    session.add_all([User(id=owner), User(id=other)])
    await session.flush()
    session.add_all([
        SourceItem(id=own_item_id, user_id=owner, storage_key="uploads/ui/legacy.jpg", item_type="photo"),
        SourceItem(id=other_item_id, user_id=other, storage_key="uploads/ui/foreign.jpg", item_type="photo"),
        ChatSession(id=chat_id, user_id=owner),
        UploadObject(storage_key=f"users/{owner}/uploads/new.jpg", user_id=owner,
                     purpose="uploads", content_type="image/jpeg"),
        UploadObject(storage_key=f"users/{owner}/avatars/new.jpg", user_id=owner,
                     purpose="avatars", content_type="image/jpeg"),
    ])
    await session.flush()
    artifacts = [
        ("previews/owned.jpg", {}),
        (None, {"storage_key": "previews/legacy-owned.jpg"}),
        (None, {"poster": {"storage_key": "derived/poster.jpg"}}),
        (None, {"frames": [{"storage_key": "derived/frame.jpg", "t_sec": 1.2}]}),
    ]
    for index, (key, payload) in enumerate(artifacts):
        session.add(DerivedArtifact(
            id=uuid4(), user_id=owner, source_item_id=own_item_id,
            artifact_type=f"test-{index}", producer="test", producer_version="1",
            input_fingerprint=str(index), storage_key=key, payload=payload,
        ))
    session.add(DerivedArtifact(
        id=uuid4(), user_id=owner, source_item_id=other_item_id,
        artifact_type="inconsistent-owner", producer="test", producer_version="1",
        input_fingerprint="foreign", storage_key="derived/inconsistent.jpg", payload={},
    ))
    session.add(ChatAttachment(
        id=uuid4(), user_id=owner, session_id=chat_id, storage_key="chat/attachments/owned.jpg",
    ))
    await session.commit()

    owned_keys = [
        "uploads/ui/legacy.jpg", "previews/owned.jpg", "previews/legacy-owned.jpg",
        "derived/poster.jpg", "derived/frame.jpg", "chat/attachments/owned.jpg",
        f"users/{owner}/uploads/new.jpg", f"users/{owner}/avatars/new.jpg",
    ]
    for key in owned_keys:
        await require_owned_download(session, owner, key)
        with pytest.raises(HTTPException) as error:
            await require_owned_download(session, other, key)
        assert error.value.status_code == 404
        assert error.value.detail == "Storage object not found"

    for key in ["uploads/ui/foreign.jpg", "derived/inconsistent.jpg", f"users/{owner}/uploads/not-registered.jpg"]:
        with pytest.raises(HTTPException) as error:
            await require_owned_download(session, owner, key)
        assert error.value.status_code == 404

    await require_owned_ingest(session, owner, f"users/{owner}/uploads/new.jpg")
    await require_owned_ingest(session, owner, "uploads/ui/legacy.jpg")
    for key in [f"users/{owner}/avatars/new.jpg", "uploads/ui/foreign.jpg", "derived/frame.jpg",
                f"users/{owner}/uploads/not-registered.jpg"]:
        with pytest.raises(HTTPException) as error:
            await require_owned_ingest(session, owner, key)
        assert error.value.status_code == 404

    with pytest.raises(HTTPException) as error:
        await require_owned_ingest(session, owner, "uploads/ui/legacy.jpg", requested_user_id=other)
    assert error.value.status_code == 403


@pytest.mark.asyncio
async def test_ingest_consumes_reservation_and_deleted_source_cannot_be_referenced(storage_session, monkeypatch):
    session = storage_session
    owner = uuid4()
    key = f"users/{owner}/uploads/new.jpg"
    session.add(User(id=owner))
    await session.flush()
    session.add(UploadObject(storage_key=key, user_id=owner, purpose="uploads", content_type="image/jpeg"))
    await session.commit()

    async def current_session():
        yield session

    app.dependency_overrides[get_session] = current_session
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id=owner, subject="test")
    monkeypatch.setattr(celery_app, "send_task", lambda *_a, **_k: SimpleNamespace(id="test-task"))
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        response = await client.post("/upload/ingest", json={"storage_key": key, "item_type": "photo"})
    assert response.status_code == 200
    assert await session.get(UploadObject, key) is None
    await require_owned_download(session, owner, key)

    await session.execute(delete(SourceItem).where(SourceItem.user_id == owner, SourceItem.storage_key == key))
    await session.commit()
    for operation in [require_owned_download, require_owned_ingest]:
        with pytest.raises(HTTPException) as error:
            await operation(session, owner, key)
        assert error.value.status_code == 404


@pytest.mark.asyncio
async def test_alternate_http_ingest_paths_cannot_forge_storage_ownership(storage_session, monkeypatch):
    session = storage_session
    owner, other, device_id, other_device_id = uuid4(), uuid4(), uuid4(), uuid4()
    token = "test-device-token"
    session.add_all([User(id=owner), User(id=other)])
    await session.flush()
    session.add_all([
        Device(id=device_id, user_id=owner, token_salt="test-salt",
               device_token_hash=devices_module._hash_token(token, get_settings().device_token_secret)),
        Device(id=other_device_id, user_id=other, token_salt="other-salt"),
    ])
    await session.flush()
    victim_key = "uploads/ui/victim.jpg"
    valid_key = f"devices/{device_id}/valid.jpg"
    foreign_binding_key = f"devices/{device_id}/foreign-binding.jpg"
    wrong_seq_key = f"devices/{device_id}/wrong-sequence.jpg"
    browser_key = f"devices/{device_id}/browser-reservation.jpg"
    session.add_all([
        SourceItem(id=uuid4(), user_id=other, storage_key=victim_key, item_type="photo"),
        UploadObject(storage_key=valid_key, user_id=owner, device_id=device_id,
                     device_seq=3, purpose="uploads", content_type="image/jpeg"),
        UploadObject(storage_key=foreign_binding_key, user_id=other, device_id=other_device_id,
                     device_seq=4, purpose="uploads", content_type="image/jpeg"),
        UploadObject(storage_key=wrong_seq_key, user_id=owner, device_id=device_id,
                     device_seq=5, purpose="uploads", content_type="image/jpeg"),
        UploadObject(storage_key=browser_key, user_id=owner, purpose="uploads", content_type="image/jpeg"),
    ])
    await session.commit()

    async def current_session():
        yield session

    app.dependency_overrides[get_session] = current_session
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id=owner, subject="test")
    monkeypatch.setattr(get_settings(), "openclaw_enabled", True)
    tasks = []
    # Every ingest path now dispatches through the durable job outbox.
    monkeypatch.setattr(celery_app, "send_task", lambda _name, args=None, **_k: tasks.append(
        "device" if args and args[0].get("storage_key", "").startswith("devices/") else "other"
    ))
    monkeypatch.setattr(devices_module, "get_storage_provider", lambda: FakeStorage())
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        response = await client.post("/api/openclaw/ingest", json={"storage_key": victim_key, "item_type": "photo"})
        assert response.status_code == 404
        response = await client.post("/storage/download-url", json={"key": victim_key})
        assert response.status_code == 404
        for key, seq in [(victim_key, 9), (foreign_binding_key, 4), (wrong_seq_key, 6), (browser_key, 7)]:
            response = await client.post("/devices/ingest", json={"object_key": key, "seq": seq},
                                         headers={"X-Device-Token": token})
            assert response.status_code == 404
        assert tasks == []
        response = await client.post("/devices/ingest", json={"object_key": valid_key, "seq": 3},
                                     headers={"X-Device-Token": token})
        assert response.status_code == 200
        assert response.json()["status"] == "queued"
        response = await client.post("/devices/ingest", json={"object_key": valid_key, "seq": 3},
                                     headers={"X-Device-Token": token})
        assert response.status_code == 200
        assert response.json()["status"] == "duplicate"
        target = await client.post("/devices/upload-url", json={"filename": "retry.jpg", "seq": 3},
                                   headers={"X-Device-Token": token})
        assert target.status_code == 200
        retry_key = target.json()["object_key"]
        assert retry_key != valid_key
        response = await client.post("/devices/ingest", json={"object_key": retry_key, "seq": 3},
                                     headers={"X-Device-Token": token})
        assert response.status_code == 200
        assert response.json()["status"] == "duplicate"
        assert await session.get(UploadObject, retry_key) is None
    assert tasks == ["device"]
    assert await session.get(UploadObject, valid_key) is None
    await require_owned_download(session, owner, valid_key)
    with pytest.raises(HTTPException) as error:
        await require_owned_download(session, owner, victim_key)
    assert error.value.status_code == 404
