"""Run the actual MCP HTTP protocol with synthetic identities and domain fixtures."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.auth import AuthUser
from app.config import Settings
from app import memory_mcp
from app.routes import text_memories


@pytest.fixture
def protocol(monkeypatch):
    settings = Settings(
        _env_file=None, redis_url="redis://localhost", qdrant_url="http://localhost",
        auth_enabled=True, web_app_url="http://localhost", mcp_enabled=True,
        text_capture_enabled=True, mcp_text_capture_enabled=True,
    )
    users = {
        "read": AuthUser(id=uuid4(), subject="api_key:read", credential_type="api_key", claims={"scopes": ["memory:read"]}),
        "write": AuthUser(id=uuid4(), subject="api_key:write", credential_type="api_key", claims={"scopes": ["memory:write"]}),
    }
    calls = []

    @asynccontextmanager
    async def session():
        yield SimpleNamespace()

    async def authenticate(credentials, session):
        if credentials.credentials not in users:
            raise HTTPException(status_code=401, detail="Invalid token")
        return users[credentials.credentials]

    async def changes(*, user, session, after, limit):
        calls.append(("changes", user.id, after, limit))
        return text_memories.TextMemoryChangesResponse(changes=[], next_cursor=after, has_more=False)

    async def ingest(request, *, user, session):
        calls.append(("ingest", user.id, request.content))
        now = datetime.now(timezone.utc)
        return text_memories.TextMemoryDetail(
            memory_id=uuid4(), original_content=request.content, content=request.content,
            provenance={"submitted_by": str(user.id)}, occurred_at=None,
            captured_at=now, updated_at=now, revision=1,
        )

    monkeypatch.setattr(memory_mcp, "get_settings", lambda: settings)
    monkeypatch.setattr(memory_mcp, "get_sessionmaker", lambda: session)
    monkeypatch.setattr(memory_mcp, "get_current_user", authenticate)
    monkeypatch.setattr(text_memories, "get_text_memory_changes", changes)
    monkeypatch.setattr(text_memories, "ingest_text_memory", ingest)
    server = memory_mcp.create_memory_mcp(settings)
    transport = memory_mcp.AuthenticatedMCP(server.streamable_http_app())

    @asynccontextmanager
    async def lifespan(app):
        async with server.session_manager.run():
            yield

    app = FastAPI(lifespan=lifespan)
    app.mount("/mcp", transport)
    with TestClient(app, base_url="http://localhost") as client:
        yield client, settings, users, calls


def rpc(client, method, params=None, token="read", headers=None):
    return client.post("/mcp/", headers={
        "Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18", **(headers or {}),
    }, json={"jsonrpc": "2.0", "id": 1, "method": method, **({"params": params} if params is not None else {})})


def test_initialize_and_tool_discovery_use_real_protocol(protocol):
    client, settings, _, _ = protocol
    response = rpc(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test-client", "version": "1"}})
    assert response.status_code == 200, response.text
    assert response.json()["result"]["serverInfo"]["name"] == "OmniMemory"
    response = rpc(client, "tools/list")
    assert response.status_code == 200, response.text
    tools = {tool["name"]: tool for tool in response.json()["result"]["tools"]}
    assert {"search_memories", "get_memory", "get_day_context", "get_changes", "ingest_memory"} == set(tools)
    assert tools["get_changes"]["annotations"]["readOnlyHint"] is True
    assert tools["ingest_memory"]["annotations"]["readOnlyHint"] is False


def test_default_tool_set_is_read_only(protocol):
    _, settings, _, _ = protocol
    settings.mcp_text_capture_enabled = False
    server = memory_mcp.create_memory_mcp(settings)
    assert "ingest_memory" not in {tool.name for tool in server._tool_manager.list_tools()}


def test_transport_rejects_missing_bad_auth_and_development_bypass(protocol):
    client, settings, _, calls = protocol
    assert client.post("/mcp/", json={}).status_code == 401
    assert rpc(client, "tools/list", token="unknown").status_code == 401
    settings.auth_enabled = False
    assert rpc(client, "tools/list").status_code == 503
    settings.mcp_enabled = False
    assert rpc(client, "tools/list").status_code == 404
    assert calls == []


def test_scope_and_identity_are_checked_per_call(protocol):
    client, _, users, calls = protocol
    response = rpc(client, "tools/call", {"name": "get_changes", "arguments": {"after": 7, "limit": 2}})
    assert response.json()["result"]["isError"] is False, response.text
    assert calls[-1] == ("changes", users["read"].id, 7, 2)
    response = rpc(client, "tools/call", {"name": "ingest_memory", "arguments": {"request": {"content": "Selected words", "idempotency_key": "op-1"}}})
    assert response.json()["result"]["isError"] is True
    assert len(calls) == 1
    response = rpc(client, "tools/call", {"name": "ingest_memory", "arguments": {"request": {"content": "Selected words", "idempotency_key": "op-1"}}}, token="write")
    assert response.json()["result"]["isError"] is False, response.text
    assert calls[-1] == ("ingest", users["write"].id, "Selected words")
    response = rpc(client, "tools/call", {"name": "get_changes", "arguments": {}}, token="write")
    assert response.json()["result"]["isError"] is True


def test_capture_cannot_spoof_owner_or_expand_to_family(protocol):
    client, _, users, calls = protocol
    for fields in [{"user_id": str(users["read"].id)}, {"visibility": "family"}]:
        response = rpc(client, "tools/call", {"name": "ingest_memory", "arguments": {"request": {"content": "Selected words", "idempotency_key": "op-2", **fields}}}, token="write")
        assert response.json()["result"]["isError"] is True
    assert calls == []


def test_origin_host_bounds_and_runtime_write_toggle(protocol):
    client, settings, _, calls = protocol
    assert rpc(client, "tools/list", headers={"Origin": "https://attacker.example"}).status_code == 403
    assert rpc(client, "tools/list", headers={"Host": "attacker.example"}).status_code == 421
    response = rpc(client, "tools/call", {"name": "search_memories", "arguments": {"query": "x" * 1001}})
    assert response.json()["result"]["isError"] is True
    settings.mcp_text_capture_enabled = False
    response = rpc(client, "tools/call", {"name": "ingest_memory", "arguments": {"request": {"content": "words", "idempotency_key": "op"}}}, token="write")
    assert response.json()["result"]["isError"] is True
    assert calls == []


@pytest.mark.asyncio
async def test_day_packet_uses_half_open_dst_bounds(monkeypatch):
    settings = Settings(_env_file=None, redis_url="redis://localhost", qdrant_url="http://localhost", web_app_url="http://localhost")
    owner = AuthUser(id=uuid4(), subject="owner")
    context = SimpleNamespace(request_context=SimpleNamespace(request=SimpleNamespace(state=SimpleNamespace(memory_user=owner))))
    observed = []

    @asynccontextmanager
    async def session():
        async def execute(statement):
            observed.append(statement)
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: []))
        yield SimpleNamespace(execute=execute)

    async def search(request, **kwargs):
        observed.append(request)
        return text_memories.TextMemorySearchResponse(memories=[], next_cursor=None)

    monkeypatch.setattr(memory_mcp, "get_sessionmaker", lambda: session)
    monkeypatch.setattr(text_memories, "search_text_memories", search)
    server = memory_mcp.create_memory_mcp(settings)
    result = await server._tool_manager.call_tool("get_day_context", {"day": "2026-11-01", "timezone_name": "America/Los_Angeles"}, context=context)
    assert result["range"] == {"start_inclusive": "2026-11-01T07:00:00+00:00", "end_exclusive": "2026-11-02T08:00:00+00:00"}
    assert observed[0].occurred_before.isoformat() == "2026-11-02T07:59:59.999999+00:00"
    assert result["coverage"]["complete"] is False
