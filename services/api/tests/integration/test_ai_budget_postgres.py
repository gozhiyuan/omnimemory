"""AI-02/ING-05: monthly AI budgets pause paid analysis; AI-01/ING-03 input capabilities."""

import os
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from app import budgets, jobs
from app.auth import AuthUser, get_current_user
from app.capabilities import validate_media_input
from app.db.job_models import ProcessingJob
from app.db.models import AiUsageEvent, Base, SourceItem, User, UserSettings
from app.db.session import get_session
from app.main import app
from app.pipeline import runner
from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")


@pytest.mark.parametrize("item_type,content_type", [
    ("photo", "image/heic"), ("photo", "image/heif"), ("photo", "image/jpeg"), ("video", "video/quicktime"),
    ("video", "video/mp4"), ("audio", "audio/mp4"), ("audio", "audio/x-m4a"), ("audio", "audio/mpeg"),
    ("document", "application/pdf"),
])
def test_iphone_and_common_formats_are_accepted(item_type, content_type):
    validate_media_input(item_type, content_type)


@pytest.mark.parametrize("item_type,content_type", [
    ("photo", "video/quicktime"), ("photo", "application/zip"), ("audio", "image/png"), ("video", "text/plain"),
])
def test_mismatched_or_unsupported_inputs_are_rejected_with_an_explanation(item_type, content_type):
    with pytest.raises(HTTPException) as exc:
        validate_media_input(item_type, content_type)
    assert exc.value.status_code == 415
    assert "supported" in exc.value.detail


def test_unknown_content_type_is_allowed_for_later_sniffing():
    validate_media_input("photo", None)


pytestmark_db = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")


@pytest.fixture
async def database():
    if not DATABASE_URL:
        pytest.skip("OMNIMEMORY_TEST_DATABASE_URL is not configured")
    schema = f"test_budget_{uuid4().hex}"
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


async def _owner(database, *, budget=1.0, spent=0.0):
    owner, item = uuid4(), uuid4()
    async with database() as session:
        session.add(User(id=owner))
        await session.flush()
        session.add(UserSettings(user_id=owner, settings={"ai": {"monthly_budget_usd": budget}}))
        session.add(SourceItem(id=item, user_id=owner, storage_key="k/1.jpg", item_type="photo"))
        if spent:
            session.add(AiUsageEvent(user_id=owner, provider="gemini", model="m", step_name="vlm", cost_usd=spent))
        await session.commit()
    return owner, item


class Step:
    def __init__(self, name, expensive, ran):
        self.name, self.version, self.is_expensive, self._ran = name, "v1", expensive, ran

    async def run(self, item, artifacts, config):
        self._ran.append(self.name)


async def _run(database, monkeypatch, item_id):
    ran = []
    monkeypatch.setattr(runner, "get_pipeline_steps", lambda item_type: [Step("metadata", False, ran), Step("vlm", True, ran)])
    monkeypatch.setattr(runner, "get_storage_provider", lambda: SimpleNamespace())
    async with database() as session:
        item = await session.get(SourceItem, item_id)
        artifacts = await runner.run_pipeline(session, item, {})
    return ran, artifacts


@pytestmark_db
async def test_over_budget_pauses_paid_steps_but_keeps_cheap_ones(database, monkeypatch):
    _, item = await _owner(database, budget=1.0, spent=1.25)
    ran, artifacts = await _run(database, monkeypatch, item)
    assert ran == ["metadata"]
    assert artifacts.get("budget_paused") is True


@pytestmark_db
async def test_under_budget_runs_everything(database, monkeypatch):
    _, item = await _owner(database, budget=5.0, spent=1.25)
    ran, artifacts = await _run(database, monkeypatch, item)
    assert ran == ["metadata", "vlm"]
    assert not artifacts.get("budget_paused")


@pytestmark_db
async def test_paused_items_resume_when_back_under_budget_and_status_is_visible(database, monkeypatch):
    owner, item = await _owner(database, budget=1.0, spent=1.25)
    async with database() as session:
        stored = await session.get(SourceItem, item)
        stored.processing_status = "paused"
        await session.commit()
    monkeypatch.setattr(jobs.celery_app, "send_task", lambda *a, **k: SimpleNamespace(id="t"))
    async with database() as session:
        assert await budgets.resume_paused(session) == 0  # still over budget
        settings = (await session.execute(select(UserSettings).where(UserSettings.user_id == owner))).scalar_one()
        settings.settings = {"ai": {"monthly_budget_usd": 10.0}}
        await session.commit()
        assert await budgets.resume_paused(session) == 1
        job = (await session.execute(select(ProcessingJob))).scalar_one()
        assert job.source_item_id == item

    async def current():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = current
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id=owner, subject="o")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            status = (await client.get("/settings/ai-budget")).json()
    finally:
        app.dependency_overrides.clear()
    assert status["budget_usd"] == 10.0 and status["spent_usd"] == pytest.approx(1.25)
    # Resumed items are pending again, so none remain paused.
    assert status["paused_items"] == 0 and status["paused"] is False
    async with database() as session:
        assert (await session.get(SourceItem, item)).processing_status == "pending"


async def _client(database, user_id, **auth):
    async def current():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = current
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id=user_id, subject="o", **auth)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytestmark_db
async def test_budget_is_set_and_cleared_without_touching_other_settings(database):
    owner, _ = await _owner(database, budget=1.0)
    async with database() as session:
        stored = (await session.execute(select(UserSettings).where(UserSettings.user_id == owner))).scalar_one()
        stored.settings = {"ai": {"monthly_budget_usd": 1.0}, "preferences": {"timezone": "Asia/Shanghai"}}
        await session.commit()
    try:
        async with await _client(database, owner) as client:
            updated = await client.put("/settings/ai-budget", json={"budget_usd": 25})
            assert updated.status_code == 200, updated.text
            assert updated.json()["budget_usd"] == 25.0
            stale = await client.put("/settings", json={"settings": {
                "preferences": {"timezone": "Asia/Shanghai"}, "ai": {"monthly_budget_usd": 1.0},
            }})
            assert stale.status_code == 200
            assert stale.json()["settings"]["ai"]["monthly_budget_usd"] == 25
            assert (await client.put("/settings/ai-budget", json={"budget_usd": -1})).status_code == 422
            cleared = await client.put("/settings/ai-budget", json={"budget_usd": None})
            assert cleared.json()["budget_usd"] is None
    finally:
        app.dependency_overrides.clear()
    async with database() as session:
        stored = (await session.execute(select(UserSettings).where(UserSettings.user_id == owner))).scalar_one()
    assert stored.settings["preferences"] == {"timezone": "Asia/Shanghai"}
    assert stored.settings["ai"] == {"monthly_budget_usd": None}


@pytestmark_db
async def test_changing_the_budget_needs_an_interactive_session(database):
    owner, _ = await _owner(database)
    try:
        async with await _client(database, owner, credential_type="api_key",
                                 claims={"api_key_id": "k", "scopes": ["memory:read", "memory:write"]}) as client:
            response = await client.put("/settings/ai-budget", json={"budget_usd": 5})
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 403


@pytestmark_db
async def test_budget_status_breaks_this_month_down_by_step_and_model(database):
    owner, _ = await _owner(database, budget=2.0)
    async with database() as session:
        session.add_all([
            AiUsageEvent(user_id=owner, provider="gemini", model="flash-lite", step_name="vlm", cost_usd=0.30),
            AiUsageEvent(user_id=owner, provider="gemini", model="flash-lite", step_name="vlm", cost_usd=0.20),
            AiUsageEvent(user_id=owner, provider="gemini", model="flash-lite", step_name="transcription", cost_usd=0.25),
            AiUsageEvent(user_id=owner, provider="gemini", model="embedding", step_name="embedding", cost_usd=0.01,
                         created_at=datetime(2020, 1, 1, tzinfo=UTC)),  # an earlier month is not counted
        ])
        await session.commit()
    try:
        async with await _client(database, owner) as client:
            status = (await client.get("/settings/ai-budget")).json()
    finally:
        app.dependency_overrides.clear()
    assert status["spent_usd"] == pytest.approx(0.75)
    assert status["by_step"] == [
        {"step": "vlm", "model": "flash-lite", "events": 2, "cost_usd": pytest.approx(0.50)},
        {"step": "transcription", "model": "flash-lite", "events": 1, "cost_usd": pytest.approx(0.25)},
    ]
