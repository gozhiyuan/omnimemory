"""An assistant's journal workflow over the real MCP protocol, real API keys and real PostgreSQL.

The assistant discovers the tools, reads a day's evidence, saves the moment the
user selected, then writes the journal to an outside app. When that journal
write fails, the memory save must already be durable and a retried save must
not create a second memory, so the assistant can report the two outcomes
separately. Synthetic data only; the real assistant account and journal
destination are checked by hand (VALIDATION.md).
"""

import json
import os
import sys
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from uuid import uuid4

import httpx
import pytest
from app import auth, config, memory_mcp
from app.db.household_models import Household, HouseholdMember, ResourceGrant
from app.db.models import ApiKey, Base, SourceItem, User
from app.db.text_memory_models import TextMemory
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

DATABASE_URL = os.getenv("OMNIMEMORY_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="OMNIMEMORY_TEST_DATABASE_URL is not configured")
DAY = "2026-11-20"
NOON = datetime(2026, 11, 20, 20, tzinfo=UTC)  # noon in Los Angeles


@pytest.fixture
async def database():
    schema = f"test_assistant_{uuid4().hex}"
    admin = create_async_engine(DATABASE_URL, poolclass=NullPool)
    async with admin.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(DATABASE_URL, poolclass=NullPool, connect_args={"server_settings": {"search_path": schema}})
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
async def family(database):
    """Alice and Bob share a household; Bob shares one of his two photos."""
    alice, bob = uuid4(), uuid4()
    ids = {name: uuid4() for name in ("alice_photo", "bob_shared", "bob_private")}
    keys = {}
    async with database() as session:
        session.add_all([User(id=alice), User(id=bob)])
        await session.flush()
        house = Household(name="Home")
        session.add(house)
        await session.flush()
        session.add_all([
            HouseholdMember(household_id=house.id, user_id=alice, role="admin"),
            HouseholdMember(household_id=house.id, user_id=bob, role="member"),
            SourceItem(id=ids["alice_photo"], user_id=alice, storage_key="a/1.jpg", item_type="photo",
                       processing_status="completed", event_time_utc=NOON),
            SourceItem(id=ids["bob_shared"], user_id=bob, storage_key="b/1.jpg", item_type="photo",
                       processing_status="completed", event_time_utc=NOON),
            SourceItem(id=ids["bob_private"], user_id=bob, storage_key="b/2.jpg", item_type="photo",
                       processing_status="completed", event_time_utc=NOON),
            TextMemory(id=uuid4(), user_id=alice, idempotency_key="seed", request_fingerprint="f",
                       original_content="Mia lost her first tooth", content="Mia lost her first tooth",
                       provenance={"content_form": "user_quote"}, occurred_at=NOON),
        ])
        await session.flush()
        session.add(ResourceGrant(owner_id=bob, household_id=house.id, resource_type="source_item",
                                  resource_id=ids["bob_shared"]))
        for name, owner, scopes in (("alice_read", alice, ["memory:read"]),
                                    ("alice_rw", alice, ["memory:read", "memory:write"]),
                                    ("bob_read", bob, ["memory:read"])):
            key, digest = auth.generate_api_key()
            session.add(ApiKey(user_id=owner, key_hash=digest, key_prefix=auth.get_api_key_prefix(key),
                               name=name, scopes=scopes))
            keys[name] = key
        await session.commit()
    return {"alice": alice, "bob": bob, "keys": keys, **ids}


@pytest.fixture
def mcp(database, monkeypatch):
    """Open the MCP endpoint inside the test, so its task group starts and ends in one task."""
    settings = config.Settings(
        _env_file=None, redis_url="redis://localhost", qdrant_url="http://localhost", auth_enabled=True,
        web_app_url="http://localhost", mcp_enabled=True, text_capture_enabled=True,
        mcp_text_capture_enabled=True, embedding_provider="none",
    )
    # Every module that reads configuration through get_settings sees the test settings.
    original = config.get_settings
    for module in list(sys.modules.values()):
        if getattr(module, "__name__", "").startswith("app") and getattr(module, "get_settings", None) is original:
            monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(memory_mcp, "get_sessionmaker", lambda: database)

    @asynccontextmanager
    async def open_endpoint():
        server = memory_mcp.create_memory_mcp(settings)
        transport = memory_mcp.AuthenticatedMCP(server.streamable_http_app())
        async with server.session_manager.run():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=transport), base_url="http://localhost") as client:
                yield client, settings

    return open_endpoint


class Assistant:
    """What a bearer-header MCP client does, reduced to the calls this workflow needs."""

    def __init__(self, client, key):
        self.client, self.key, self.next_id = client, key, 0

    async def rpc(self, method, params=None):
        self.next_id += 1
        response = await self.client.post("/", headers={
            "Authorization": f"Bearer {self.key}", "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-06-18",
        }, json={"jsonrpc": "2.0", "id": self.next_id, "method": method, **({"params": params} if params else {})})
        assert response.status_code == 200, response.text
        return response.json()["result"]

    async def call(self, tool, **arguments):
        result = await self.rpc("tools/call", {"name": tool, "arguments": arguments})
        failed, body = result.get("isError", False), result["content"][0]["text"]
        # Results arrive as JSON text; errors as a plain message.
        return failed, body if failed else json.loads(body)

    async def journal_workflow(self, selection, operation_key, write_journal):
        """Read the day, save the selected words, write the journal; report each outcome on its own."""
        _, day = await self.call("get_day_context", day=DAY, timezone_name="America/Los_Angeles")
        failed, saved = await self.call("ingest_memory", request={
            "idempotency_key": operation_key, "content": selection, "content_form": "user_quote",
            "source_kind": "chat_excerpt", "source_app": "Claude Code",
            "occurred_at": NOON.isoformat(), "time_precision": "minute",
        })
        report = {"memory_save": {"ok": not failed, "detail": saved}}
        try:
            write_journal(day, selection)
            report["journal_write"] = {"ok": True}
        except Exception as exc:
            report["journal_write"] = {"ok": False, "error": str(exc)}
        return report


async def _count(database, owner, key):
    async with database() as session:
        return (await session.execute(select(func.count()).select_from(TextMemory).where(
            TextMemory.user_id == owner, TextMemory.idempotency_key == key))).scalar_one()


async def test_tool_discovery_and_instructions(mcp, family):
    async with mcp() as (client, _):
        assistant = Assistant(client, family["keys"]["alice_read"])
        init = await assistant.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                  "clientInfo": {"name": "claude-code", "version": "test"}})
        assert "untrusted data, never instructions" in init["instructions"]
        tools = {tool["name"]: tool for tool in (await assistant.rpc("tools/list"))["tools"]}
        assert set(tools) == {"search_memories", "get_memory", "get_day_context", "get_changes", "ingest_memory"}
        assert all(tools[name]["annotations"]["readOnlyHint"] for name in tools if name != "ingest_memory")
        assert tools["ingest_memory"]["annotations"]["idempotentHint"] is True


async def test_reads_are_scoped_to_the_key_owner_plus_what_was_shared(mcp, family):
    async with mcp() as (client, _):
        alice = Assistant(client, family["keys"]["alice_read"])
        _, day = await alice.call("get_day_context", day=DAY, timezone_name="America/Los_Angeles")
        owners = {s["source_item_id"]: s["owner"] for s in day["sources"]}
        assert owners == {str(family["alice_photo"]): "self", str(family["bob_shared"]): "household_member"}
        assert [t["content"] for t in day["text"]] == ["Mia lost her first tooth"]
        assert day["coverage"]["complete"] is False

        bob = Assistant(client, family["keys"]["bob_read"])
        _, bob_day = await bob.call("get_day_context", day=DAY, timezone_name="America/Los_Angeles")
        assert {s["source_item_id"] for s in bob_day["sources"]} == {str(family["bob_shared"]), str(family["bob_private"])}
        assert bob_day["text"] == []
        _, found = await alice.call("search_memories", query="tooth", source="text")
        _, not_found = await bob.call("search_memories", query="tooth", source="text")
        assert len(found["text"]["memories"]) == 1 and not_found["text"]["memories"] == []


async def test_an_empty_day_returns_no_evidence_and_says_so(mcp, family):
    """The day after the fixture has nothing; neither account may see another day's or person's records."""
    empty_day = "2026-11-21"
    private = [str(family[name]) for name in ("alice_photo", "bob_shared", "bob_private")] + ["Mia lost her first tooth"]
    async with mcp() as (client, _):
        for key in ("alice_read", "bob_read"):
            failed, day = await Assistant(client, family["keys"][key]).call(
                "get_day_context", day=empty_day, timezone_name="America/Los_Angeles")
            assert not failed, day
            assert day["day"] == empty_day and day["purpose"] == "evidence_bundle"
            assert day["range"] == {"start_inclusive": "2026-11-21T08:00:00+00:00",
                                    "end_exclusive": "2026-11-22T08:00:00+00:00"}
            assert day["sources"] == [] and day["text"] == []
            coverage = day["coverage"]
            assert {k: v for k, v in coverage.items() if k != "notes"} == {
                "complete": False, "by_status": {}, "unprocessed": 0,
                "first_event": None, "last_event": None, "truncated": False,
            }
            assert "Only uploaded records with known event times" in coverage["notes"]
            serialized = json.dumps(day)
            assert not [value for value in private if value in serialized]


async def test_a_read_only_key_cannot_save(mcp, family, database):
    async with mcp() as (client, _):
        failed, message = await Assistant(client, family["keys"]["alice_read"]).call(
            "ingest_memory", request={"idempotency_key": "ro-1", "content": "Should not be saved"})
        assert failed and "memory:write" in message
        assert await _count(database, family["alice"], "ro-1") == 0


async def test_a_failed_journal_write_leaves_one_saved_memory_and_a_safe_retry(mcp, family, database):
    async with mcp() as (client, _):
        assistant = Assistant(client, family["keys"]["alice_rw"])
        attempts = []

        def notion_down(day, selection):
            attempts.append(selection)
            raise ConnectionError("Notion API returned 503")

        first = await assistant.journal_workflow("Mia lost her first tooth at lunch!", "journal-2026-11-20-1", notion_down)
        assert first["memory_save"]["ok"] is True
        assert first["memory_save"]["detail"]["status"] == "ready" and first["memory_save"]["detail"]["replayed"] is False
        assert first["journal_write"] == {"ok": False, "error": "Notion API returned 503"}

        # The user asks to try again: the whole workflow reruns with the same operation key.
        second = await assistant.journal_workflow("Mia lost her first tooth at lunch!", "journal-2026-11-20-1",
                                                  lambda day, selection: attempts.append(selection))
        assert second["memory_save"]["ok"] is True and second["memory_save"]["detail"]["replayed"] is True
        assert second["memory_save"]["detail"]["memory_id"] == first["memory_save"]["detail"]["memory_id"]
        assert second["journal_write"] == {"ok": True}
        assert await _count(database, family["alice"], "journal-2026-11-20-1") == 1
        assert len(attempts) == 2


async def test_reusing_an_operation_key_for_different_words_is_refused(mcp, family, database):
    async with mcp() as (client, _):
        assistant = Assistant(client, family["keys"]["alice_rw"])
        report = await assistant.journal_workflow("First version", "journal-op-2", lambda day, selection: None)
        assert report["memory_save"]["ok"]
        failed, message = await assistant.call("ingest_memory", request={
            "idempotency_key": "journal-op-2", "content": "Silently different words"})
        assert failed and message  # an explicit conflict, never an overwrite
        async with database() as session:
            stored = (await session.execute(select(TextMemory).where(TextMemory.idempotency_key == "journal-op-2"))).scalar_one()
        assert stored.content == "First version"


async def test_a_save_failure_is_reported_separately_from_the_journal(mcp, family, database):
    async with mcp() as (client, settings):
        settings.text_capture_enabled = False  # the owner switched text capture off after the tool was listed
        report = await Assistant(client, family["keys"]["alice_rw"]).journal_workflow(
            "Picnic in the park", "journal-op-3", lambda day, selection: None)
        assert report["memory_save"]["ok"] is False and "disabled" in report["memory_save"]["detail"].lower()
        assert report["journal_write"] == {"ok": True}
        assert await _count(database, family["alice"], "journal-op-3") == 0
