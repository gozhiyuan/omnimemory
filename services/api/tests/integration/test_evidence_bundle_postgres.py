"""API-01/QUAL-01: a day's evidence bundle with honest coverage (real PostgreSQL)."""

import os
from datetime import UTC, date, datetime
from uuid import uuid4

import httpx
import pytest
from app.auth import AuthUser, get_current_user
from app.changes import record_change
from app.db.household_models import Household, HouseholdMember, ResourceGrant
from app.db.models import Base, ProcessedContext, SourceItem, User
from app.db.session import get_session
from app.db.text_memory_models import TextMemory
from app.evidence import build_day_bundle
from app.main import app
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")
DAY = date(2026, 11, 1)  # America/Los_Angeles: 07:00Z Nov 1 .. 08:00Z Nov 2 (DST ends that day)


@pytest.fixture
async def database():
    schema = f"test_evidence_{uuid4().hex}"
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


async def _day(database):
    alice, bob = uuid4(), uuid4()
    morning, late, failed, bob_item, outside = (uuid4() for _ in range(5))
    async with database() as session:
        session.add_all([User(id=alice), User(id=bob)])
        await session.flush()
        house = Household(name="Home")
        session.add(house)
        await session.flush()
        session.add_all([
            HouseholdMember(household_id=house.id, user_id=alice, role="admin"),
            HouseholdMember(household_id=house.id, user_id=bob, role="member"),
            SourceItem(id=morning, user_id=alice, storage_key="a/1", item_type="photo", processing_status="completed",
                       event_time_utc=datetime(2026, 11, 1, 16, tzinfo=UTC), event_time_source="exif"),
            # 23:30 local after DST ends = 07:30Z next day: still Nov 1 locally.
            SourceItem(id=late, user_id=alice, storage_key="a/2", item_type="audio", processing_status="pending",
                       event_time_utc=datetime(2026, 11, 2, 7, 30, tzinfo=UTC), event_time_source="client"),
            SourceItem(id=failed, user_id=alice, storage_key="a/3", item_type="video", processing_status="failed",
                       processing_error="download failed", event_time_utc=datetime(2026, 11, 1, 18, tzinfo=UTC)),
            SourceItem(id=bob_item, user_id=bob, storage_key="b/1", item_type="photo", processing_status="completed",
                       event_time_utc=datetime(2026, 11, 1, 17, tzinfo=UTC)),
            SourceItem(id=outside, user_id=alice, storage_key="a/4", item_type="photo",
                       event_time_utc=datetime(2026, 11, 2, 9, tzinfo=UTC)),
        ])
        await session.flush()
        session.add_all([
            ResourceGrant(owner_id=bob, household_id=house.id, resource_type="source_item", resource_id=bob_item),
            ProcessedContext(user_id=alice, context_type="activity_context", title="Farmers market",
                             summary="Bought apples", source_item_ids=[morning], is_episode=False,
                             vector_text="x", processor_versions={"edited_by_user": True},
                             event_time_utc=datetime(2026, 11, 1, 16, tzinfo=UTC)),
            TextMemory(id=uuid4(), user_id=alice, idempotency_key="t", request_fingerprint="f",
                       original_content="Mia lost her first tooth", content="Mia lost her first tooth",
                       provenance={"content_form": "user_quote", "source_app": "ChatGPT"},
                       occurred_at=datetime(2026, 11, 1, 20, tzinfo=UTC)),
        ])
        await record_change(session, alice, "source_item", morning, "created")
        await session.commit()
    return alice, bob, morning, late, failed, bob_item, outside


async def test_bundle_has_evidence_coverage_and_a_change_cursor(database):
    alice, bob, morning, late, failed, bob_item, outside = await _day(database)
    async with database() as session:
        bundle = await build_day_bundle(session, alice, DAY, "America/Los_Angeles")
    ids = [s["source_item_id"] for s in bundle["sources"]]
    assert set(ids) == {str(morning), str(late), str(failed), str(bob_item)} and str(outside) not in ids
    shared = next(s for s in bundle["sources"] if s["source_item_id"] == str(bob_item))
    assert shared["owner"] == "household_member"
    market = next(s for s in bundle["sources"] if s["source_item_id"] == str(morning))
    assert market["descriptions"][0]["origin"] == "corrected_by_owner"
    assert bundle["text"][0]["content"] == "Mia lost her first tooth"
    assert bundle["text"][0]["content_form"] == "user_quote"
    coverage = bundle["coverage"]
    assert coverage["complete"] is False
    assert coverage["by_status"] == {"completed": 2, "pending": 1, "failed": 1}
    assert coverage["unprocessed"] == 2
    assert coverage["first_event"].startswith("2026-11-01T08:00") and coverage["last_event"].startswith("2026-11-01T23:30")
    assert bundle["range"] == {"start_inclusive": "2026-11-01T07:00:00+00:00", "end_exclusive": "2026-11-02T08:00:00+00:00"}
    assert bundle["change_cursor"] >= 1 and bundle["as_of"]


async def test_bundle_route_and_timezone_validation(database):
    alice, *_ = await _day(database)

    async def session():
        async with database() as value:
            yield value

    app.dependency_overrides[get_session] = session
    app.dependency_overrides[get_current_user] = lambda: AuthUser(id=alice, subject="a")
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            ok = await client.get("/memory/days/2026-11-01", params={"timezone": "America/Los_Angeles"})
            bad = await client.get("/memory/days/2026-11-01", params={"timezone": "Mars/Base"})
    finally:
        app.dependency_overrides.clear()
    assert ok.status_code == 200 and ok.json()["purpose"] == "evidence_bundle"
    assert bad.status_code == 422
