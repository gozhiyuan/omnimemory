"""ING-04: durable per-user OAuth state with PKCE, per-user sync, download recovery."""

import base64
import hashlib
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from app import oauth_states
from app.auth import AuthUser, get_current_user
from app.db.models import Base, DataConnection, SourceItem, User
from app.db.oauth_models import OAuthState
from app.db.session import get_session
from app.main import app
from app.routes import integrations
from app.tasks import google_photos
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")


@pytest.fixture
async def database():
    schema = f"test_oauth_{uuid4().hex}"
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


async def _user(database):
    user_id = uuid4()
    async with database() as session:
        session.add(User(id=user_id))
        await session.commit()
    return user_id


async def test_state_is_durable_single_use_and_expires(database):
    owner = await _user(database)
    async with database() as session:
        state, challenge = await oauth_states.create(session, owner, "google_photos")
    async with database() as session:  # a different worker or a restart
        consumed = await oauth_states.consume(session, state, "google_photos")
    assert consumed.user_id == owner
    expected = base64.urlsafe_b64encode(hashlib.sha256(consumed.code_verifier.encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected
    async with database() as session:
        assert await oauth_states.consume(session, state, "google_photos") is None
        late, _ = await oauth_states.create(session, owner, "google_photos")
        row = (await session.execute(select(OAuthState))).scalars().all()[-1]
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        await session.commit()
        assert await oauth_states.consume(session, late, "google_photos") is None
        assert await oauth_states.consume(session, "not-a-state", "google_photos") is None


async def test_auth_url_and_callback_use_pkce_and_bind_tokens_to_the_initiator(database, monkeypatch):
    owner = await _user(database)
    config = SimpleNamespace(
        google_photos_client_id="client", google_photos_client_secret="secret",
        google_photos_redirect_uri="https://home.example/api/integrations/google/photos/callback",
        google_photos_scopes=["https://www.googleapis.com/auth/photospicker.mediaitems.readonly"],
        web_app_url="https://home.example/",
    )
    monkeypatch.setattr(integrations, "settings", config)
    exchanged, stored = {}, {}

    async def fake_exchange(code, code_verifier):
        exchanged.update(code=code, verifier=code_verifier)
        return {"access_token": "at", "expires_in": 3600}

    async def fake_store(session, user_id, token_data, access_token, expires_at):
        stored["user_id"] = user_id

    monkeypatch.setattr(integrations, "_exchange_google_photos_code", fake_exchange)
    monkeypatch.setattr(integrations, "store_google_photos_tokens", fake_store)

    async def session():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id=owner, subject="o")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            auth = (await client.get("/integrations/google/photos/auth-url")).json()
            query = parse_qs(urlsplit(auth["auth_url"]).query)
            assert query["code_challenge_method"] == ["S256"] and query["code_challenge"][0]
            callback = await client.get("/integrations/google/photos/callback",
                                        params={"code": "c-1", "state": auth["state"]})
            replay = await client.get("/integrations/google/photos/callback",
                                      params={"code": "c-2", "state": auth["state"]})
    finally:
        app.dependency_overrides.clear()
    assert "status=connected" in callback.headers["location"]
    assert "invalid_state" in replay.headers["location"]
    assert stored == {"user_id": owner} and exchanged["code"] == "c-1"
    challenge = base64.urlsafe_b64encode(hashlib.sha256(exchanged["verifier"].encode()).digest()).rstrip(b"=").decode()
    assert challenge == query["code_challenge"][0]


async def test_scheduled_sync_covers_every_user_and_never_the_development_user(database, monkeypatch):
    alice, bob = await _user(database), await _user(database)
    async with database() as session:
        for owner in (alice, bob):
            session.add(DataConnection(user_id=owner, provider="google_photos", status="active",
                                       config={"picker_session_id": "p"}))
        await session.commit()
    seen = []

    async def fake_sync_one(connection_id, session_id):
        seen.append(connection_id)
        return {"status": "completed", "ingested": 0, "total": 0}

    monkeypatch.setattr(google_photos, "isolated_session", lambda: database())
    monkeypatch.setattr(google_photos, "_sync_connection", fake_sync_one)
    result = await google_photos._sync_google_photos(None, None)
    assert result["connections"] == 2 and len(seen) == 2
    bad = await google_photos._sync_google_photos(None, "not-a-uuid")
    assert bad["status"] == "error"


async def test_failed_download_marks_the_item_and_does_not_stop_the_batch(database, monkeypatch):
    owner = await _user(database)
    connection = SimpleNamespace(id=None, user_id=owner)
    async with database() as session:
        row = DataConnection(user_id=owner, provider="google_photos", status="active", config={})
        session.add(row)
        await session.commit()
        connection.id = row.id
    attempts = []

    async def flaky_download(url, token):
        attempts.append(url)
        raise httpx.ConnectError("network dropped")

    monkeypatch.setattr(google_photos, "isolated_session", lambda: database())
    monkeypatch.setattr(google_photos, "_download_media", flaky_download)
    monkeypatch.setattr(google_photos, "DOWNLOAD_RETRY_DELAYS", (0, 0))
    item = {"id": "m-1", "mediaFile": {"baseUrl": "https://lh3.googleusercontent.com/m1", "mimeType": "image/jpeg"}}
    assert await google_photos._ingest_media_item(connection, item, "token", "picker") is None
    assert len(attempts) == 3
    async with database() as session:
        stored = (await session.execute(select(SourceItem))).scalar_one()
    assert stored.processing_status == "failed"
    assert "download" in stored.processing_error
