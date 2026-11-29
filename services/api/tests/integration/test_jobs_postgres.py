"""Durable processing jobs: outbox dispatch, recovery, retries (real PostgreSQL)."""

import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from app import jobs
from app.auth import AuthUser, get_current_user
from app.db.job_models import ProcessingJob
from app.db.models import Base, SourceItem, User
from app.db.session import get_session
from app.db.storage_models import UploadObject
from app.main import app
from app.tasks import process_item as worker
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")


@pytest.fixture
async def database():
    schema = f"test_jobs_{uuid4().hex}"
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


class Broker:
    def __init__(self):
        self.sent, self.down = [], False

    def send_task(self, name, args=None, **kwargs):
        if self.down:
            raise ConnectionError("broker unavailable")
        self.sent.append((name, args[0]["job_id"]))
        return SimpleNamespace(id=f"task-{len(self.sent)}")


@pytest.fixture
def broker(monkeypatch):
    fake = Broker()
    monkeypatch.setattr(jobs, "celery_app", fake)
    return fake


async def _item(database, owner=None):
    owner, item_id = owner or uuid4(), uuid4()
    async with database() as session:
        session.add(User(id=owner))
        await session.flush()
        session.add(SourceItem(id=item_id, user_id=owner, storage_key=f"users/{owner}/uploads/a.jpg", item_type="photo"))
        await session.commit()
    return owner, item_id


async def _job(database, job_id):
    async with database() as session:
        return await session.get(ProcessingJob, job_id)


async def test_ingest_commits_job_with_item_and_survives_broker_outage(database, broker):
    owner = uuid4()
    key = f"users/{owner}/uploads/new.jpg"
    async with database() as session:
        session.add(User(id=owner))
        await session.flush()
        session.add(UploadObject(storage_key=key, user_id=owner, purpose="uploads", content_type="image/jpeg"))
        await session.commit()

    async def current():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = current
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id=owner, subject="o")
    broker.down = True
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/upload/ingest", json={"storage_key": key, "item_type": "photo"})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200, response.text
    async with database() as session:
        job = (await session.execute(select(ProcessingJob))).scalar_one()
    assert job.status == "queued" and str(job.source_item_id) == response.json()["item_id"]

    broker.down = False
    async with database() as session:
        assert await jobs.dispatch_pending(session) == 1
    assert broker.sent == [("pipeline.process_item", str(job.id))]
    assert (await _job(database, job.id)).status == "dispatched"


async def test_one_active_job_per_item(database, broker):
    owner, item_id = await _item(database)
    async with database() as session:
        first = await jobs.enqueue_item_job(session, owner, item_id, {"item_id": str(item_id)})
        second = await jobs.enqueue_item_job(session, owner, item_id, {"item_id": str(item_id)})
        await session.commit()
    assert first.id == second.id


async def test_stale_dispatch_and_crashed_worker_are_recovered(database, broker):
    owner, item_id = await _item(database)
    async with database() as session:
        job = await jobs.enqueue_item_job(session, owner, item_id, {"item_id": str(item_id)})
        await session.commit()
        await jobs.dispatch_pending(session)
    long_ago = datetime.now(UTC) - timedelta(hours=2)
    async with database() as session:
        stored = await session.get(ProcessingJob, job.id)
        stored.dispatched_at = long_ago
        await session.commit()
        assert await jobs.dispatch_pending(session) == 1
    assert len(broker.sent) == 2

    async with database() as session:
        assert await jobs.start_job(session, job.id) is not None
        stored = await session.get(ProcessingJob, job.id)
        stored.heartbeat_at = long_ago
        await session.commit()
        assert await jobs.recover_stale(session) == 1
    recovered = await _job(database, job.id)
    assert recovered.status == "queued" and recovered.attempts == 1


async def test_failures_back_off_then_stop_and_duplicates_are_ignored(database, broker):
    owner, item_id = await _item(database)
    async with database() as session:
        job = await jobs.enqueue_item_job(session, owner, item_id, {"item_id": str(item_id)}, max_attempts=2)
        await session.commit()
    for expected in ("queued", "failed"):
        async with database() as session:
            pending = await session.get(ProcessingJob, job.id)
            pending.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
            await session.commit()
            attempt = await jobs.start_job(session, job.id)
            assert attempt is not None
            await jobs.finish_job(session, job.id, attempt.attempts, error="model timeout")
        stored = await _job(database, job.id)
        assert stored.status == expected
        if expected == "queued":
            assert stored.next_attempt_at > datetime.now(UTC)
            async with database() as session:
                assert await jobs.dispatch_pending(session) == 0  # backing off
    assert stored.last_error == "model timeout" and stored.attempts == 2

    async with database() as session:
        done = await jobs.enqueue_item_job(session, owner, item_id, {"item_id": str(item_id)})
        await session.commit()
        attempt = await jobs.start_job(session, done.id)
        await jobs.finish_job(session, done.id, attempt.attempts)
        assert await jobs.start_job(session, done.id) is None


async def test_recovery_fences_stale_workers_and_stops_after_attempt_limit(database):
    owner, item_id = await _item(database)
    async with database() as session:
        job = await jobs.enqueue_item_job(session, owner, item_id, {}, max_attempts=2)
        await session.commit()
        job_id = job.id
        first = await jobs.start_job(session, job_id)
        assert first.attempts == 1
        first.heartbeat_at = datetime.now(UTC) - timedelta(hours=2)
        await session.commit()
        await jobs.require_lease(session, job_id, 1)
        async with database() as recovery:
            assert await jobs.recover_stale(recovery) == 0
        await session.rollback()
    async with database() as recovery:
        assert await jobs.recover_stale(recovery) == 1
        second = await jobs.start_job(recovery, job_id)
        assert second.attempts == 2
        second.heartbeat_at = datetime.now(UTC) - timedelta(hours=2)
        await recovery.commit()
    async with database() as stale_worker:
        with pytest.raises(jobs.LostJobLease):
            await jobs.checkpoint(stale_worker, job_id, 1, "caption")
        with pytest.raises(jobs.LostJobLease):
            await jobs.finish_job(stale_worker, job_id, 1)
    async with database() as recovery:
        assert await jobs.recover_stale(recovery) == 1
        assert await jobs.start_job(recovery, job_id) is None
    failed = await _job(database, job_id)
    assert failed.status == "failed" and failed.attempts == 2
    assert "attempt limit" in failed.last_error


async def test_worker_records_step_checkpoints_and_completion(database, broker, monkeypatch):
    owner, item_id = await _item(database)
    async with database() as session:
        job = await jobs.enqueue_item_job(session, owner, item_id, {"item_id": str(item_id)})
        await session.commit()

    async def fake_pipeline(session, item, payload, on_step_done=None, on_step_start=None):
        for name in ("fetch_blob", "caption"):
            await on_step_done(name)

    async def no_openclaw(session, item):
        return None

    def sessions():
        return database()

    monkeypatch.setattr(worker, "run_pipeline", fake_pipeline)
    monkeypatch.setattr(worker, "_sync_openclaw_contexts_for_item", no_openclaw)
    monkeypatch.setattr(worker, "isolated_session", sessions)
    result = await worker._process_payload({"item_id": str(item_id), "job_id": str(job.id)})
    assert result["status"] == "completed"
    stored = await _job(database, job.id)
    assert stored.status == "succeeded"
    assert stored.checkpoint["completed_steps"] == ["fetch_blob", "caption"]
    duplicate = await worker._process_payload({"item_id": str(item_id), "job_id": str(job.id)})
    assert duplicate["status"] == "skipped"


async def _client(database, user):
    async def current():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = current
    app.dependency_overrides[get_current_user] = lambda: user
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


async def test_owner_sees_job_status_and_can_request_reprocessing(database, broker):
    owner, item_id = await _item(database)
    other = uuid4()
    try:
        async with await _client(database, AuthUser(id=owner, subject="o")) as client:
            response = await client.post(f"/timeline/items/{item_id}/reprocess")
            assert response.status_code == 200, response.text
            job_id = response.json()["job_id"]
            again = await client.post(f"/timeline/items/{item_id}/reprocess")
            assert again.json()["job_id"] == job_id  # one active job per item
            listed = (await client.get("/memory/jobs")).json()["jobs"]
            assert [(j["job_id"], j["source_item_id"], j["status"]) for j in listed] == [
                (job_id, str(item_id), "dispatched"),
            ]
        async with await _client(database, AuthUser(id=other, subject="x")) as client:
            assert (await client.post(f"/timeline/items/{item_id}/reprocess")).status_code == 404
            assert (await client.get("/memory/jobs")).json()["jobs"] == []
        key = AuthUser(id=owner, subject="k", credential_type="api_key", claims={"api_key_id": "k", "scopes": ["memory:write"]})
        async with await _client(database, key) as client:
            assert (await client.post(f"/timeline/items/{item_id}/reprocess")).status_code == 403
    finally:
        app.dependency_overrides.clear()


# Recovery timing. A healthy stage holds the job row lock for its whole
# duration (run_pipeline: lease, step, checkpoint, commit), so recovery never
# depends on the heartbeat for it. A dead worker's connection, and lock, are
# gone, so only HEARTBEAT_TIMEOUT stands between a crash and the retry.

async def test_a_crashed_worker_is_retried_within_minutes(database):
    assert jobs.HEARTBEAT_TIMEOUT <= timedelta(minutes=5)
    owner, item_id = await _item(database)
    async with database() as session:
        job = await jobs.enqueue_item_job(session, owner, item_id, {})
        await session.commit()
        await jobs.start_job(session, job.id)
        stored = await session.get(ProcessingJob, job.id)
        stored.heartbeat_at = datetime.now(UTC) - jobs.HEARTBEAT_TIMEOUT + timedelta(seconds=30)
        await session.commit()
        assert await jobs.recover_stale(session) == 0  # not yet
        stored.heartbeat_at = datetime.now(UTC) - jobs.HEARTBEAT_TIMEOUT - timedelta(seconds=5)
        await session.commit()
        assert await jobs.recover_stale(session) == 1


async def test_a_healthy_stage_longer_than_the_timeout_is_not_retried(database, broker, monkeypatch):
    import asyncio

    monkeypatch.setattr(jobs, "HEARTBEAT_TIMEOUT", timedelta(milliseconds=200))
    owner, item_id = await _item(database)
    async with database() as session:
        job = await jobs.enqueue_item_job(session, owner, item_id, {"item_id": str(item_id)})
        await session.commit()

    async def slow_pipeline(session, item, payload, on_step_done=None, on_step_start=None):
        # Same order as pipeline.runner.run_pipeline: lease, work, checkpoint, commit.
        for name in ("fetch_blob", "video_understanding"):
            await on_step_start()
            await asyncio.sleep(1.5)  # a long model call, far beyond the timeout
            await on_step_done(name)
            await session.commit()

    async def no_openclaw(session, item):
        return None

    monkeypatch.setattr(worker, "run_pipeline", slow_pipeline)
    monkeypatch.setattr(worker, "_sync_openclaw_contexts_for_item", no_openclaw)
    monkeypatch.setattr(worker, "isolated_session", database)
    recovered = []

    async def sweeper():
        while True:
            async with database() as recovery:
                recovered.append(await jobs.recover_stale(recovery))
            await asyncio.sleep(0.1)

    sweeping = asyncio.create_task(sweeper())
    try:
        result = await worker._process_payload({"item_id": str(item_id), "job_id": str(job.id)})
    finally:
        sweeping.cancel()
    assert result["status"] == "completed"
    assert len(recovered) > 10 and sum(recovered) == 0
    stored = await _job(database, job.id)
    assert stored.status == "succeeded" and stored.attempts == 1


async def test_a_worker_whose_connection_dies_mid_stage_is_recovered(database, monkeypatch):
    monkeypatch.setattr(jobs, "HEARTBEAT_TIMEOUT", timedelta(milliseconds=200))
    owner, item_id = await _item(database)
    async with database() as setup:
        job = await jobs.enqueue_item_job(setup, owner, item_id, {})
        await setup.commit()
    dying = database()
    await jobs.start_job(dying, job.id)
    await jobs.require_lease(dying, job.id, 1)  # mid-stage: holds the row lock
    pid = (await dying.execute(text("select pg_backend_pid()"))).scalar_one()
    async with database() as recovery:
        assert await jobs.recover_stale(recovery) == 0  # the live lock protects it
        # What happens when the worker container is killed: its connection ends.
        await recovery.execute(text("select pg_terminate_backend(:pid)"), {"pid": pid})
        await recovery.commit()
    import asyncio
    await asyncio.sleep(0.3)
    async with database() as recovery:
        assert await jobs.recover_stale(recovery) == 1
    recovered = await _job(database, job.id)
    assert recovered.status == "queued" and "stopped responding" in recovered.last_error
    try:
        await dying.close()
    except Exception:
        pass
