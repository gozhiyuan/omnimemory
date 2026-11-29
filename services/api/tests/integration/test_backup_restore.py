"""Backup, verification, empty-environment restore, and deletion reconciliation.

Needs OMNIMEMORY_TEST_DATABASE_URL, OMNIMEMORY_TEST_S3_ENDPOINT, and PostgreSQL
client tools matching the server. Set OMNIMEMORY_TEST_PG_PREFIX (for example
``docker exec -i omni-test-pg``) to run pg_dump/pg_restore inside the database
container; the database is then addressed as seen from that container.
"""

import os
import shlex
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from app import backup
from app.changes import record_change
from app.db.migrator import run_migrations
from app.db.models import DailySummary, ProcessedContext, SourceItem, User
from app.forgetting import is_forgotten, remember_forgotten
from app.db.text_memory_models import TextMemory
from app.storage import S3StorageProvider
from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
S3_ENDPOINT = os.getenv("OMNIMEMORY_TEST_S3_ENDPOINT")
PG_PREFIX = shlex.split(os.getenv("OMNIMEMORY_TEST_PG_PREFIX", ""))
pytestmark = pytest.mark.skipif(not (DATABASE_URL and S3_ENDPOINT), reason="Disposable PostgreSQL and S3 are required")


def _target(database: str) -> backup.DatabaseTarget:
    url = make_url(DATABASE_URL)
    host, port = (url.host, url.port or 5432)
    if PG_PREFIX:  # tools run inside the database container
        host, port = "localhost", 5432
    return backup.DatabaseTarget(host=host, port=port, user=url.username, password=url.password,
                                 database=database, command_prefix=PG_PREFIX)


def _store() -> S3StorageProvider:
    config = SimpleNamespace(
        s3_endpoint_url=S3_ENDPOINT, s3_public_url=None, s3_region="us-east-1", s3_force_path_style=True,
        s3_access_key_id=os.getenv("OMNIMEMORY_TEST_S3_ACCESS_KEY", "testkey"),
        s3_secret_access_key=os.getenv("OMNIMEMORY_TEST_S3_SECRET_KEY", "testsecret123"),
        bucket_originals=f"bk-{uuid4().hex[:12]}",
    )
    store = S3StorageProvider(settings=config)
    store.client.create_bucket(Bucket=config.bucket_originals)
    return store


async def _create_database(name: str) -> None:
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f'CREATE DATABASE "{name}"'))
    await admin.dispose()


async def _drop_database(name: str) -> None:
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool, isolation_level="AUTOCOMMIT")
    async with admin.connect() as connection:
        await connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    await admin.dispose()


def _engine(name: str):
    return create_async_engine(make_url(DATABASE_URL).set(database=name), poolclass=NullPool)


@pytest.fixture
async def source(tmp_path):
    name = f"bk_src_{uuid4().hex[:10]}"
    await _create_database(name)
    engine = _engine(name)
    async with engine.begin() as connection:
        await connection.execute(text('CREATE EXTENSION IF NOT EXISTS "pgcrypto"'))
    await run_migrations(engine)
    store = _store()
    owner, kept, doomed = uuid4(), uuid4(), uuid4()
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        session.add(User(id=owner))
        await session.flush()
        for item_id in (kept, doomed):
            key = f"users/{owner}/uploads/{item_id}.jpg"
            store.store(key, f"photo {item_id}".encode(), "image/jpeg")
            session.add(SourceItem(
                id=item_id, user_id=owner, storage_key=key, item_type="photo",
                provider="google_photos", external_id=str(item_id),
            ))
        session.add(TextMemory(id=uuid4(), user_id=owner, idempotency_key="t", request_fingerprint="f",
                               original_content="We moved house", content="We moved house", provenance={}))
        await session.commit()
    yield SimpleNamespace(name=name, engine=engine, factory=factory, store=store, owner=owner,
                          kept=kept, doomed=doomed, dest=tmp_path / "backups")
    await engine.dispose()
    await _drop_database(name)


async def test_backup_writes_verifiable_manifest_and_detects_tampering(source):
    result = await backup.create_backup(source.dest, _target(source.name), source.store, source.factory)
    manifest = backup.verify_backup(result)
    assert manifest["counts"]["source_items"] == 2
    assert manifest["counts"]["objects"] == 2
    assert "020" in manifest["schema_versions"]
    (result / "objects" / manifest["objects"][0]["key"]).write_bytes(b"tampered")
    with pytest.raises(backup.BackupError):
        backup.verify_backup(result)


async def test_restore_into_empty_environment_then_refuses_a_non_empty_one(source):
    result = await backup.create_backup(source.dest, _target(source.name), source.store, source.factory)
    target_name = f"bk_dst_{uuid4().hex[:10]}"
    await _create_database(target_name)
    engine = _engine(target_name)
    target_store = _store()
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        report = await backup.restore_backup(result, _target(target_name), target_store, factory)
        assert report["restored_objects"] == 2 and report["reindex_required"] is True
        async with factory() as session:
            assert (await session.execute(select(func.count()).select_from(SourceItem))).scalar_one() == 2
        key = f"users/{source.owner}/uploads/{source.kept}.jpg"
        assert target_store.fetch(key) == f"photo {source.kept}".encode()
        with pytest.raises(backup.BackupError):
            await backup.restore_backup(result, _target(target_name), target_store, factory)
    finally:
        await engine.dispose()
        await _drop_database(target_name)


async def test_restoring_an_older_backup_does_not_resurrect_later_deletions(source):
    shared_summary = uuid4()
    now = datetime.now(UTC)
    async with source.factory() as session:
        session.add(ProcessedContext(
            id=shared_summary, user_id=source.owner, context_type="daily_summary",
            title="Old brief", summary="Includes two photos", vector_text="Includes two photos",
            event_time_utc=now, is_episode=True, source_item_ids=[source.kept, source.doomed],
            processor_versions={"daily_summary_date": now.date().isoformat()},
        ))
        session.add(DailySummary(user_id=source.owner, summary_date=now.date(), summary="Includes two photos"))
        await session.commit()
    old = await backup.create_backup(source.dest, _target(source.name), source.store, source.factory)
    # After that backup, the owner forgets one photo.
    async with source.factory() as session:
        item = await session.get(SourceItem, source.doomed)
        source.store.delete(item.storage_key)
        await remember_forgotten(session, source.owner, item.provider, item.external_id)
        await session.delete(item)
        await record_change(session, source.owner, "source_item", source.doomed, "deleted")
        await session.commit()
    newer = await backup.create_backup(source.dest, _target(source.name), source.store, source.factory)

    target_name = f"bk_dst_{uuid4().hex[:10]}"
    await _create_database(target_name)
    engine = _engine(target_name)
    target_store = _store()
    try:
        factory = async_sessionmaker(engine, expire_on_commit=False)
        report = await backup.restore_backup(
            old, _target(target_name), target_store, factory, reconcile_with=[newer / "tombstones.jsonl"],
        )
        assert report["reconciled_deletions"] == 1
        async with factory() as session:
            assert await session.get(SourceItem, source.doomed) is None
            assert await session.get(SourceItem, source.kept) is not None
            assert await session.get(ProcessedContext, shared_summary) is None
            assert (await session.execute(select(DailySummary))).scalars().all() == []
            assert await is_forgotten(session, source.owner, "google_photos", str(source.doomed))
        listed = target_store.client.list_objects_v2(Bucket=target_store.settings.bucket_originals)
        keys = {entry["Key"] for entry in listed.get("Contents", [])}
        assert keys == {f"users/{source.owner}/uploads/{source.kept}.jpg"}
    finally:
        await engine.dispose()
        await _drop_database(target_name)


async def test_pre_upgrade_backup_and_restore_from_migration_017(source, monkeypatch):
    import app.db.migrator as migrator

    legacy_database = f"bk_legacy_{uuid4().hex[:10]}"
    target_database = f"bk_dst_{uuid4().hex[:10]}"
    await _create_database(legacy_database)
    await _create_database(target_database)
    legacy_engine, target_engine = _engine(legacy_database), _engine(target_database)
    try:
        migrations = list(migrator._migration_files())
        with monkeypatch.context() as legacy:
            legacy.setattr(migrator, "_migration_files", lambda: [p for p in migrations if p.name[:3] <= "017"])
            await run_migrations(legacy_engine)
        factory = async_sessionmaker(legacy_engine, expire_on_commit=False)
        saved = await backup.create_backup(source.dest, _target(legacy_database), _store(), factory)
        assert backup.verify_backup(saved)["schema_versions"][-1] == "017"
        assert (saved / "tombstones.jsonl").read_text() == ""
        target_factory = async_sessionmaker(target_engine, expire_on_commit=False)
        await backup.restore_backup(saved, _target(target_database), _store(), target_factory)
        async with target_factory() as session:
            assert await backup._has_table(session, "import_tombstones")
            assert await backup._has_table(session, "memory_changes")
    finally:
        await legacy_engine.dispose()
        await target_engine.dispose()
        await _drop_database(legacy_database)
        await _drop_database(target_database)



def test_backup_directory_must_not_share_the_media_disk(tmp_path):
    media = tmp_path / "media"
    media.mkdir()
    with pytest.raises(backup.BackupError):
        backup.require_separate_disk(tmp_path / "backups", media)
    backup.require_separate_disk(tmp_path / "backups", media, allow_same_disk=True)
