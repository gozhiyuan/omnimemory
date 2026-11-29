"""SEC-09: authenticated writes are audited with actor, target, and outcome only."""

import os
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from app.auth import AuthUser, get_current_user
from app.db.audit_models import AuditEvent
from app.db.models import Base, SourceItem, User
from app.db.session import get_session
from app.main import app
from app.routes import timeline as timeline_module
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")


@pytest.fixture
async def database():
    schema = f"test_audit_{uuid4().hex}"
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
async def api(database, monkeypatch):
    current = {}
    monkeypatch.setattr(timeline_module.celery_app, "send_task", lambda *a, **k: None)
    monkeypatch.setattr(timeline_module, "delete_context_embeddings", lambda ids: None)
    monkeypatch.setattr(timeline_module, "upsert_context_embeddings", lambda contexts: None)
    monkeypatch.setattr(timeline_module, "get_storage_provider", lambda: SimpleNamespace(delete=lambda key: None))

    async def session():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_user] = lambda: current["user"]
    previous_audit = app.state.audit_session_factory
    app.state.audit_session_factory = database
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
        def act(user):
            current["user"] = user
            return client
        yield act
    app.dependency_overrides.clear()
    app.state.audit_session_factory = previous_audit


async def _events(database):
    async with database() as session:
        return (await session.execute(select(AuditEvent).order_by(AuditEvent.created_at))).scalars().all()


async def test_deletion_is_audited_without_request_bodies(api, database):
    owner, item_id = uuid4(), uuid4()
    async with database() as session:
        session.add(User(id=owner))
        await session.flush()
        session.add(SourceItem(id=item_id, user_id=owner, storage_key="k/1.jpg", item_type="photo"))
        await session.commit()
    person = AuthUser(id=owner, subject="o")
    assert (await api(person).delete(f"/timeline/items/{item_id}")).status_code == 200
    assert (await api(person).delete(f"/timeline/items/{uuid4()}")).status_code == 404
    assert (await api(person).get("/timeline/items")).status_code in (200, 422)  # reads are not audited

    events = await _events(database)
    assert [(e.action, e.status_code) for e in events] == [
        ("DELETE /timeline/items/{item_id}", 200), ("DELETE /timeline/items/{item_id}", 404),
    ]
    assert events[0].actor_user_id == owner and events[0].credential_type == "oidc"
    assert events[0].target == {"item_id": str(item_id)}


async def test_api_key_writes_record_the_key_and_owners_read_only_their_events(api, database):
    owner, other = uuid4(), uuid4()
    key = AuthUser(id=owner, subject="k", credential_type="api_key",
                   claims={"api_key_id": "key-7", "scopes": ["memory:read"]})
    denied = await api(key).delete(f"/timeline/items/{uuid4()}")
    assert denied.status_code == 403
    await api(AuthUser(id=other, subject="x")).delete(f"/timeline/items/{uuid4()}")

    events = await _events(database)
    mine = [e for e in events if e.actor_user_id == owner]
    assert len(mine) == 1 and mine[0].api_key_id == "key-7" and mine[0].status_code == 403

    listed = await api(AuthUser(id=owner, subject="o")).get("/settings/audit-events")
    assert listed.status_code == 200
    assert [e["action"] for e in listed.json()["events"]] == ["DELETE /timeline/items/{item_id}"]
    assert (await api(key).get("/settings/audit-events")).status_code == 403
