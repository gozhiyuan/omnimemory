"""MIG-01: operator-controlled claim of legacy development-user data (real PostgreSQL)."""

import os
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app import legacy_claim
from app.changes import record_change
from app.db.migrator import run_migrations
from app.db.models import DEFAULT_TEST_USER_ID, ApiKey, ProcessedContext, SourceItem, User, UserIdentity, UserSettings
from app.db.text_memory_models import TextMemory
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")
LEGACY = DEFAULT_TEST_USER_ID


@pytest.fixture
async def factory():
    schema = f"test_claim_{uuid4().hex}"
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto" WITH SCHEMA public'))
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool,
                                 connect_args={"server_settings": {"search_path": f"{schema},public"}})
    try:
        await run_migrations(engine)  # migration 001 seeds the legacy development user
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


async def _seed(factory, *, bind_target=True):
    target, item = uuid4(), uuid4()
    async with factory() as session:
        session.add(User(id=target, email="person@example.test"))
        await session.flush()
        if bind_target:
            session.add(UserIdentity(user_id=target, issuer="https://issuer.example/", subject="person"))
        session.add(SourceItem(id=item, user_id=LEGACY, storage_key="uploads/ui/old.jpg", item_type="photo"))
        await session.flush()
        session.add_all([
            ProcessedContext(user_id=LEGACY, context_type="activity_context", title="Old", summary="Old day",
                             source_item_ids=[item], is_episode=False, vector_text="old", processor_versions={},
                             event_time_utc=datetime(2025, 5, 1, tzinfo=UTC)),
            TextMemory(id=uuid4(), user_id=LEGACY, idempotency_key="k", request_fingerprint="f",
                       original_content="hello", content="hello", provenance={}),
            UserSettings(user_id=LEGACY, settings={"preferences": {"language": "zh"}, "legacy_only": True}),
            UserSettings(user_id=target, settings={"preferences": {"language": "en"}}),
            ApiKey(user_id=LEGACY, name="dev", key_hash="h" * 64, key_prefix="omni_sk_dev", scopes=["write"]),
        ])
        await record_change(session, LEGACY, "source_item", item, "created")
        await session.commit()
    return target, item


async def _count(factory, model, user_id):
    async with factory() as session:
        return (await session.execute(select(func.count()).select_from(model).where(model.user_id == user_id))).scalar_one()


async def test_dry_run_reports_without_changing_anything(factory):
    target, _ = await _seed(factory)
    report = await legacy_claim.claim(factory, LEGACY, target, apply=False, reassign_vectors=lambda *a: None)
    assert report["applied"] is False
    assert report["tables"]["source_items"] == 1 and report["tables"]["text_memories"] == 1
    assert report["tables"]["memory_changes"] == 1
    assert await _count(factory, SourceItem, LEGACY) == 1


async def test_apply_moves_everything_private_and_revokes_legacy_keys(factory):
    target, item = await _seed(factory)
    moved = []
    report = await legacy_claim.claim(factory, LEGACY, target, apply=True,
                                      reassign_vectors=lambda old, new: moved.append((old, new)))
    assert report["applied"] is True
    for model in (SourceItem, ProcessedContext, TextMemory):
        assert await _count(factory, model, LEGACY) == 0
        assert await _count(factory, model, target) == 1
    assert moved == [(LEGACY, target)]
    async with factory() as session:
        settings = (await session.execute(select(UserSettings).where(UserSettings.user_id == target))).scalar_one()
        assert settings.settings["preferences"]["language"] == "en"  # the person's own choice wins
        assert settings.settings["legacy_only"] is True               # nothing is silently dropped
        key = (await session.execute(select(ApiKey))).scalar_one()
        assert key.user_id == LEGACY and key.revoked_at is not None   # dev keys never gain the person's data
        grants = (await session.execute(text("SELECT count(*) FROM resource_grants"))).scalar_one()
        assert grants == 0                                            # claimed data stays private


async def test_claim_refuses_unbound_or_identical_targets(factory):
    target, _ = await _seed(factory, bind_target=False)
    with pytest.raises(legacy_claim.ClaimError):
        await legacy_claim.claim(factory, LEGACY, target, apply=True, reassign_vectors=lambda *a: None)
    with pytest.raises(legacy_claim.ClaimError):
        await legacy_claim.claim(factory, LEGACY, LEGACY, apply=True, reassign_vectors=lambda *a: None)
    assert await _count(factory, SourceItem, LEGACY) == 1


async def test_a_conflicting_record_stops_the_claim_with_nothing_changed(factory):
    from datetime import date

    from app.db.models import DailySummary

    target, _ = await _seed(factory)
    async with factory() as session:
        session.add_all([
            DailySummary(user_id=LEGACY, summary_date=date(2025, 5, 1), summary="legacy", summary_metadata={}),
            DailySummary(user_id=target, summary_date=date(2025, 5, 1), summary="mine", summary_metadata={}),
        ])
        await session.commit()
    with pytest.raises(legacy_claim.ClaimError, match="daily_summaries"):
        await legacy_claim.claim(factory, LEGACY, target, apply=True, reassign_vectors=lambda *a: None)
    assert await _count(factory, SourceItem, LEGACY) == 1
    assert await _count(factory, SourceItem, target) == 0
