"""Exercise the complete SQL upgrade and first-login races on disposable Postgres."""

import asyncio
import os
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.auth import _ensure_oidc_user
from app.db.migrator import run_migrations
from app.db.models import User, UserIdentity


DATABASE_URL = os.environ.get("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="An expendable PostgreSQL URL is required")


@pytest_asyncio.fixture
async def migrated_database():
    schema = f"migration_test_{uuid4().hex}"
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto" WITH SCHEMA public'))
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool, connect_args={"server_settings": {"search_path": f"{schema},public"}})
    try:
        applied = await run_migrations(engine)
        assert applied
        assert await run_migrations(engine) == []
        yield engine
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


@pytest.mark.asyncio
async def test_upgrade_preserves_legacy_user_and_separates_new_identity(migrated_database):
    factory = async_sessionmaker(migrated_database, expire_on_commit=False)
    async with factory() as session:
        legacy = (await session.execute(select(User).where(User.email == "test-user@example.com"))).scalar_one()
        user = await _ensure_oidc_user(session, {"iss": "https://trusted.example/", "sub": str(legacy.id), "email_verified": False})
        assert user.id != legacy.id
        assert await session.get(User, legacy.id) is not None


@pytest.mark.asyncio
async def test_concurrent_first_login_uses_one_binding(migrated_database):
    factory = async_sessionmaker(migrated_database, expire_on_commit=False)
    payload = {"iss": "https://trusted.example/", "sub": "simultaneous-login", "email": "same@example.test", "email_verified": True}

    async def login():
        async with factory() as session:
            return (await _ensure_oidc_user(session, payload)).id

    ids = await asyncio.gather(*(login() for _ in range(6)))
    assert len(set(ids)) == 1
    async with factory() as session:
        bindings = (await session.execute(select(UserIdentity))).scalars().all()
        assert len(bindings) == 1


@pytest.mark.asyncio
async def test_unbound_legacy_account_blocks_new_identity_until_bound(migrated_database):
    factory = async_sessionmaker(migrated_database, expire_on_commit=False)
    legacy_id = uuid4()
    async with factory() as session:
        session.add(User(id=legacy_id, email="legacy@example.test"))
        await session.commit()
    payload = {"iss": "https://trusted.example/", "sub": "fresh-subject", "email_verified": False}
    async with factory() as session:
        with pytest.raises(Exception) as exc:
            await _ensure_oidc_user(session, payload)
        assert getattr(exc.value, "status_code", None) == 409
    async with factory() as session:
        session.add(UserIdentity(user_id=legacy_id, issuer="https://trusted.example/", subject="legacy-subject"))
        await session.commit()
    async with factory() as session:
        user = await _ensure_oidc_user(session, payload)
        assert user.id != legacy_id
