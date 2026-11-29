"""Resumable multipart uploads against real PostgreSQL and an S3-compatible store.

Requires OMNIMEMORY_TEST_DATABASE_URL and OMNIMEMORY_TEST_S3_ENDPOINT (plus
OMNIMEMORY_TEST_S3_ACCESS_KEY / OMNIMEMORY_TEST_S3_SECRET_KEY), e.g. a
disposable RustFS container. A random bucket is created per test.
"""

import asyncio
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from app import jobs, upload_sessions
from app.auth import AuthUser, get_current_user
from app.db.job_models import ProcessingJob
from app.db.models import Base, SourceItem, User
from app.db.session import get_session
from app.db.storage_models import UploadObject
from app.db.upload_session_models import UploadSession
from app.main import app
from app.routes import storage as storage_routes
from app.storage import S3StorageProvider
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
S3_ENDPOINT = os.getenv("OMNIMEMORY_TEST_S3_ENDPOINT")
pytestmark = pytest.mark.skipif(
    not (DATABASE_URL and S3_ENDPOINT), reason="Disposable PostgreSQL and S3 endpoints are required"
)
PART = 5 * 1024 * 1024  # S3 minimum for non-final parts


@pytest.fixture
async def database():
    schema = f"test_upload_sessions_{uuid4().hex}"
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
def storage(monkeypatch):
    config = SimpleNamespace(
        s3_endpoint_url=S3_ENDPOINT, s3_public_url=None, s3_region="us-east-1", s3_force_path_style=True,
        s3_access_key_id=os.getenv("OMNIMEMORY_TEST_S3_ACCESS_KEY", "testkey"),
        s3_secret_access_key=os.getenv("OMNIMEMORY_TEST_S3_SECRET_KEY", "testsecret123"),
        bucket_originals=f"test-{uuid4().hex[:12]}",
    )
    provider = S3StorageProvider(settings=config)
    provider.client.create_bucket(Bucket=config.bucket_originals)
    monkeypatch.setattr(storage_routes, "get_storage_provider", lambda: provider)
    monkeypatch.setattr(upload_sessions, "get_storage_provider", lambda: provider)
    monkeypatch.setattr(upload_sessions, "MIN_PART_SIZE", PART)
    monkeypatch.setattr(jobs.celery_app, "send_task", lambda *a, **k: SimpleNamespace(id="task"))
    return provider


@pytest.fixture
async def as_user(database, storage):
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


async def _owner(database):
    user_id = uuid4()
    async with database() as session:
        session.add(User(id=user_id))
        await session.commit()
    return user_id


async def _put_part(url, body):
    async with httpx.AsyncClient() as raw:
        response = await raw.put(url, content=body)
        response.raise_for_status()
        return response.headers["ETag"]


async def test_interrupted_upload_resumes_completes_and_ingests_once(as_user, database):
    owner = await _owner(database)
    client = as_user(owner)
    body = os.urandom(PART) + b"tail-of-the-video"
    create = {"idempotency_key": "phone-clip-1", "filename": "clip.mov",
              "content_type": "video/quicktime", "size_bytes": len(body)}
    session = (await client.post("/storage/upload-sessions", json=create)).json()
    assert session["part_size"] == PART and session["total_parts"] == 2
    assert (await client.post("/storage/upload-sessions", json=create)).json()["session_id"] == session["session_id"]

    sid = session["session_id"]
    urls = (await client.post(f"/storage/upload-sessions/{sid}/parts", json={"part_numbers": [1, 2]})).json()["urls"]
    first_etag = await _put_part(urls["1"], body[:PART])
    # The phone loses connectivity here, then asks what the server already has.
    resumed = (await client.get(f"/storage/upload-sessions/{sid}")).json()
    assert [p["part_number"] for p in resumed["uploaded_parts"]] == [1]
    fresh = (await client.post(f"/storage/upload-sessions/{sid}/parts", json={"part_numbers": [2]})).json()["urls"]
    second_etag = await _put_part(fresh["2"], body[PART:])

    done = await client.post(f"/storage/upload-sessions/{sid}/complete", json={"parts": [
        {"part_number": 1, "etag": first_etag}, {"part_number": 2, "etag": second_etag},
    ]})
    assert done.status_code == 200, done.text
    key = done.json()["storage_key"]
    assert key.startswith(f"users/{owner}/uploads/")
    again = await client.post(f"/storage/upload-sessions/{sid}/complete", json={"parts": []})
    assert again.json()["storage_key"] == key  # retried completion is a no-op

    ingest = {"storage_key": key, "item_type": "video"}
    first, retry = await asyncio.gather(
        client.post("/upload/ingest", json=ingest),
        client.post("/upload/ingest", json=ingest),
    )
    assert first.status_code == retry.status_code == 200
    assert first.json()["item_id"] == retry.json()["item_id"]
    async with database() as db:
        assert len((await db.execute(select(SourceItem))).scalars().all()) == 1
        assert len((await db.execute(select(ProcessingJob))).scalars().all()) == 1


async def test_reselecting_an_expired_upload_renews_the_same_session(as_user, database):
    client = as_user(await _owner(database))
    payload = {
        "idempotency_key": "renewable", "filename": "clip.mov",
        "content_type": "video/quicktime", "size_bytes": 2048,
    }
    original = (await client.post("/storage/upload-sessions", json=payload)).json()
    sid = original["session_id"]
    async with database() as db:
        row = await db.get(UploadSession, sid)
        previous_upload = row.provider_upload_id
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await db.commit()

    renewed = await client.post("/storage/upload-sessions", json=payload)
    assert renewed.status_code == 200, renewed.text
    assert renewed.json()["session_id"] == sid and renewed.json()["status"] == "active"
    async with database() as db:
        row = await db.get(UploadSession, sid)
        assert row.provider_upload_id != previous_upload
        assert row.expires_at > datetime.now(UTC)


async def test_completion_rejects_a_size_mismatch(as_user, database):
    client = as_user(await _owner(database))
    session = (await client.post("/storage/upload-sessions", json={
        "idempotency_key": "short", "filename": "a.m4a", "content_type": "audio/mp4", "size_bytes": 2048,
    })).json()
    sid = session["session_id"]
    url = (await client.post(f"/storage/upload-sessions/{sid}/parts", json={"part_numbers": [1]})).json()["urls"]["1"]
    etag = await _put_part(url, b"x" * 1000)
    response = await client.post(f"/storage/upload-sessions/{sid}/complete", json={"parts": [{"part_number": 1, "etag": etag}]})
    assert response.status_code == 409
    async with database() as db:
        assert (await db.execute(select(UploadObject))).scalars().all() == []


async def test_cancel_and_expiry_abort_the_multipart_upload(as_user, database, storage):
    client = as_user(await _owner(database))
    make = lambda key: client.post("/storage/upload-sessions", json={
        "idempotency_key": key, "filename": "p.heic", "content_type": "image/heic", "size_bytes": 10,
    })
    cancelled = (await make("cancel-me")).json()["session_id"]
    assert (await client.delete(f"/storage/upload-sessions/{cancelled}")).json()["status"] == "aborted"
    assert (await client.post(f"/storage/upload-sessions/{cancelled}/parts", json={"part_numbers": [1]})).status_code == 409

    expired = (await make("expire-me")).json()["session_id"]
    async with database() as db:
        row = await db.get(UploadSession, expired)
        row.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await db.commit()
        assert await upload_sessions.abort_expired(db) == 1
        refreshed = await db.get(UploadSession, expired)
        assert refreshed.status == "expired"
    pending = storage.client.list_multipart_uploads(Bucket=storage.settings.bucket_originals).get("Uploads", [])
    assert pending == []


async def test_sessions_are_private_and_keys_are_not_reused_for_other_files(as_user, database):
    owner, other = await _owner(database), await _owner(database)
    payload = {"idempotency_key": "same", "filename": "a.jpg", "content_type": "image/jpeg", "size_bytes": 10}
    sid = (await as_user(owner).post("/storage/upload-sessions", json=payload)).json()["session_id"]
    assert (await as_user(other).get(f"/storage/upload-sessions/{sid}")).status_code == 404
    conflict = await as_user(owner).post("/storage/upload-sessions", json={**payload, "size_bytes": 11})
    assert conflict.status_code == 409
    read_key = as_user(owner, credential_type="api_key", claims={"api_key_id": "k", "scopes": ["memory:read"]})
    assert (await read_key.post("/storage/upload-sessions", json={**payload, "idempotency_key": "n"})).status_code == 403
